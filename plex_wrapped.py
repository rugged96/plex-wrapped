#!/usr/bin/env python3
"""
plex_wrapped.py - a Spotify Wrapped style recap for your Plex server, built from Tautulli history.

Makes one self-contained HTML page per user (swipeable cards, works on a phone).
No pip installs needed, just Python 3.8+.

Usage:
  python3 plex_wrapped.py --url http://192.168.1.10:8181 --apikey YOUR_KEY
  python3 plex_wrapped.py --url ... --apikey ... --year 2025 --users alice,bob
  python3 plex_wrapped.py --url ... --apikey ... --music            # Plexamp / music recap
  python3 plex_wrapped.py --url ... --apikey ... --music --exclude-artists "Enya" --night-cutoff 22
  python3 plex_wrapped.py --json history.json ...                    # use a saved get_history dump instead

Tautulli API key: Tautulli > Settings > Web Interface > API.
Output: ./wrapped/<user>.html  (open in a browser, or host it anywhere static)
"""
import argparse, datetime as dt, html, json, os, re, sys, urllib.parse, urllib.request
from collections import Counter, defaultdict

# ---------- tunables ----------
MIN_VIDEO_SECS = 300      # ignore video plays under 5 min (trailers, accidental clicks)
MIN_TRACK_SECS = 30       # ignore skipped songs
MAX_LIVE_SECS = 4 * 3600  # Live TV left running all night skews everything
MOVIE_DONE_PCT = 70       # a movie "counts" as watched at 70%+
# ------------------------------

def fetch(url, key):
    q = urllib.parse.urlencode({"apikey": key, "cmd": "get_history", "length": 1000000, "grouping": 1})
    with urllib.request.urlopen(f"{url.rstrip('/')}/api/v2?{q}", timeout=120) as r:
        return json.load(r)["response"]["data"]["data"]

def load(args):
    if args.json:
        d = json.load(open(args.json))
        if isinstance(d, dict):
            d = d.get("response", d).get("data", d)
            d = d.get("data", d) if isinstance(d, dict) else d
        return d
    return fetch(args.url, args.apikey)

def clean(rows):
    # blank out NaN/"nan" values (CSV or spreadsheet exports produce these)
    out = []
    for r in rows:
        out.append({k: (None if v is None or (isinstance(v, float) and v != v) or str(v).lower() == "nan" else v)
                    for k, v in r.items()})
    return out

def secs(r):
    return int(r.get("play_duration") or r.get("duration") or 0)

def local(ts, tz):
    t = dt.datetime.fromtimestamp(int(ts), dt.timezone.utc)
    if tz:
        try:
            from zoneinfo import ZoneInfo
            return t.astimezone(ZoneInfo(tz))
        except Exception:
            pass
    return t.astimezone()

def e(s):
    return html.escape(str(s))

def hrs(s):
    h = s / 3600
    return f"{h:.0f}" if h >= 10 else f"{h:.1f}"

def plural(n, w):
    return f"{n:,} {w}{'' if n == 1 else 's'}"

def hour_label(h):
    return {0: "midnight", 12: "noon"}.get(h, f"{h % 12} {'AM' if h < 12 else 'PM'}")

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MON = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]

# ---------- stats ----------
def video_stats(rows, year, tz):
    keep = []
    for r in rows:
        if r.get("media_type") not in ("episode", "movie"):
            continue
        s = secs(r)
        if s < MIN_VIDEO_SECS or (str(r.get("live")) == "1" and s > MAX_LIVE_SECS):
            continue
        r = dict(r, _t=local(r["started"], tz), _s=s)
        keep.append(r)
    by_year = Counter()
    for r in keep:
        by_year[r["_t"].year] += r["_s"]
    cur = [r for r in keep if r["_t"].year == year]
    if not cur:
        return None
    tv = [r for r in cur if r["media_type"] == "episode"]
    mv = [r for r in cur if r["media_type"] == "movie"]
    show_secs, show_eps = Counter(), defaultdict(set)
    for r in tv:
        show_secs[r["grandparent_title"]] += r["_s"]
        show_eps[r["grandparent_title"]].add(r.get("rating_key"))
    mv_secs = Counter()
    for r in mv:
        if float(r.get("percent_complete") or 0) >= MOVIE_DONE_PCT:
            y = r.get("year")
            mv_secs[f'{r["title"]} ({int(float(y))})' if y else r["title"]] += r["_s"]
    months, hours, wdays, days = [0] * 12, [0] * 24, Counter(), set()
    for r in cur:
        months[r["_t"].month - 1] += r["_s"]
        hours[r["_t"].hour] += 1
        wdays[r["_t"].weekday()] += r["_s"]
        days.add(r["_t"].date())
    # biggest single-day binge of one show
    binge = Counter((r["grandparent_title"], r["_t"].date()) for r in tv)
    (b_show, b_day), b_n = binge.most_common(1)[0] if binge else ((None, None), 0)
    top = show_secs.most_common(1)[0][0] if show_secs else None
    top_first = min((r["_t"] for r in tv if r["grandparent_title"] == top), default=None)
    return dict(
        total=sum(r["_s"] for r in cur), tv=sum(r["_s"] for r in tv), mv=sum(r["_s"] for r in mv),
        eps=len({r.get("rating_key") for r in tv}), shows=len(show_secs), movies=len(mv_secs),
        top_shows=show_secs.most_common(5), show_eps={k: len(v) for k, v in show_eps.items()},
        top_movies=mv_secs.most_common(5), top=top, top_first=top_first,
        months=months, hours=hours, wday=wdays.most_common(1)[0][0], days=len(days),
        binge=(b_show, b_day, b_n), by_year=dict(sorted(by_year.items())),
    )

def music_stats(rows, year, tz, exclude, cutoff):
    exclude = {a.strip().lower() for a in exclude if a.strip()}
    keep = []
    for r in rows:
        if r.get("media_type") != "track" or secs(r) < MIN_TRACK_SECS:
            continue
        artist = str(r.get("original_title") or r.get("grandparent_title") or "Unknown")
        if artist.lower() in exclude or str(r.get("grandparent_title") or "").lower() in exclude:
            continue
        t = local(r["started"], tz)
        if cutoff is not None and (t.hour >= cutoff or t.hour < 5):
            continue
        keep.append(dict(r, _t=t, _s=secs(r), _a=artist))
    by_year = Counter()
    for r in keep:
        by_year[r["_t"].year] += r["_s"]
    cur = [r for r in keep if r["_t"].year == year]
    if not cur:
        return None
    art, trk, alb = Counter(), Counter(), Counter()
    for r in cur:
        art[r["_a"]] += 1
        trk[(r["title"], r["_a"])] += 1
        alb[(r.get("parent_title"), r["_a"])] += 1
    months, hours, wdays, days = [0] * 12, [0] * 24, Counter(), set()
    for r in cur:
        months[r["_t"].month - 1] += r["_s"]
        hours[r["_t"].hour] += 1
        wdays[r["_t"].weekday()] += r["_s"]
        days.add(r["_t"].date())
    top = art.most_common(1)[0][0]
    return dict(
        total=sum(r["_s"] for r in cur), plays=len(cur), artists=len(art), tracks=len(trk),
        top_artists=art.most_common(5), top_tracks=trk.most_common(5), top_albums=alb.most_common(3),
        top=top, top_first=min(r["_t"] for r in cur if r["_a"] == top),
        months=months, hours=hours, wday=wdays.most_common(1)[0][0], days=len(days),
        by_year=dict(sorted(by_year.items())),
    )

def personality(s, music):
    peak = max(range(24), key=lambda h: s["hours"][h])
    if music:
        if s["top_artists"][0][1] / s["plays"] > 0.2:
            return "The Loyalist", "One artist carried your year. You know what you like."
        if s["artists"] > 150:
            return "The Explorer", "You roamed the library and rarely played the same thing twice."
        if peak < 10:
            return "The Morning Soundtrack", "Music starts your day before anything else does."
        return "The Steady Rotation", "A deep bench of favorites you keep coming back to."
    if s["movies"] and s["mv"] > s["tv"]:
        return "The Film Buff", "Movies first, episodes when there's time."
    if s["binge"][2] >= 6:
        return "The Binger", "Once a show hooks you, the rest of the night is spoken for."
    if peak >= 22 or peak < 4:
        return "The Night Owl", "Your best viewing happens after everyone else is asleep."
    if s["shows"] >= 40:
        return "The Sampler", "You try everything and let the good ones stick."
    return "The One-More-Episode Type", "Steady, loyal, and always up for one more."

# ---------- html ----------
def rank(items):
    return "\n".join(f'<li><span class="n">{i}</span><span class="t">{t}</span><span class="c">{c}</span></li>'
                     for i, (t, c) in enumerate(items, 1))

def card(cls, kicker, body):
    return f'<section class="card {cls}"><div class="inner"><div class="kicker">{e(kicker)}</div>{body}</div></section>'

def build(name, s, year, music):
    peak = max(range(24), key=lambda h: s["hours"][h])
    pm = max(range(12), key=lambda m: s["months"][m])
    ptitle, pdesc = personality(s, music)
    yrs = [y for y in s["by_year"] if y <= year][-7:]
    prev = s["by_year"].get(year - 1)
    cards = [f'''<section class="card c1"><div class="blob" style="width:340px;height:340px;background:#06b6d4;top:-90px;right:-120px"></div>
<div class="blob" style="width:260px;height:260px;background:#ff4f9a;bottom:-70px;left:-90px"></div>
<div class="inner"><div class="kicker">{'Plexamp' if music else 'Plex'} · {year}</div>
<h1>{e(name)}, your year {'in music' if music else 'on screen'}.</h1><p class="muted">Tap or swipe to start.</p></div></section>''']
    vs = ""
    if prev:
        d = (s["total"] - prev) / prev * 100
        vs = f" That's {abs(d):.0f}% {'more' if d >= 0 else 'less'} than {year - 1}."
    if music:
        mins = s["total"] // 60
        cards.append(card("c6", "Total listening", f'<div class="big">{mins:,}</div><h2>minutes</h2><p>{plural(s["plays"], "play")} on {plural(s["days"], "day")}.{vs}</p>'))
        a, n = s["top_artists"][0]
        cards.append(card("c4", f"Your #1 artist of {year}", f'<h1>{e(a)}.</h1><p>{plural(n, "play")}.</p><p class="muted">First play of the year: {s["top_first"]:%B %-d}.</p>'))
        cards.append(card("c8", "Top artists", f'<ol class="rank">{rank([(e(a), n) for a, n in s["top_artists"]])}</ol><p class="muted">{plural(s["artists"], "artist")} in all.</p>'))
        cards.append(card("c11", "Top songs", f'<ol class="rank">{rank([(f"{e(t)}<small>{e(a)}</small>", n) for (t, a), n in s["top_tracks"]])}</ol>'))
    else:
        cards.append(card("c6", "Total watch time", f'<div class="big">{hrs(s["total"])}</div><h2>hours</h2><p>You pressed play on {plural(s["days"], "day")}.{vs}</p>'))
        cards.append(card("c11", "The split", f'<ol class="rank"><li><span class="n">{hrs(s["tv"])}</span><span class="t">hours of TV<small>{plural(s["eps"], "episode")} across {plural(s["shows"], "show")}</small></span></li><li><span class="n">{hrs(s["mv"])}</span><span class="t">hours of movies<small>{plural(s["movies"], "movie")} watched to the end</small></span></li></ol>'))
        if s["top"]:
            cards.append(card("c4", f"Your #1 show of {year}", f'<h1>{e(s["top"])}.</h1><p>{hrs(s["top_shows"][0][1])} hours. {plural(s["show_eps"][s["top"]], "episode")}.</p><p class="muted">You started on {s["top_first"]:%B %-d}.</p>'))
            cards.append(card("c8", "Top shows", f'<ol class="rank">{rank([(e(t), hrs(v) + " hrs") for t, v in s["top_shows"]])}</ol>'))
        b_show, b_day, b_n = s["binge"]
        if b_n >= 3:
            cards.append(card("c13", "Binge record", f'<div class="big">{b_n}</div><h2>episodes of {e(b_show)} in one day</h2><p>{b_day:%A, %B %-d}.</p>'))
        if s["top_movies"]:
            cards.append(card("c9", "Top movies", f'<ol class="rank">{rank([(e(t), hrs(v) + " hrs") for t, v in s["top_movies"]])}</ol>'))
    cards.append(card("c3", "When you press play", f'<h2>Peak hour: {hour_label(peak)}.</h2><svg id="hours" viewBox="0 0 340 170" width="100%"></svg><p class="muted">{DAYS[s["wday"]]} is your biggest day.</p>'))
    cards.append(card("c5", "Month by month", f'<h2>{MONTHS[pm]} was your biggest month.</h2><svg id="months" viewBox="0 0 340 170" width="100%"></svg>'))
    if len(yrs) > 1:
        cards.append(card("c7", "Year over year", f'<h2>{"Minutes" if music else "Hours"} by year</h2><svg id="years" viewBox="0 0 340 170" width="100%"></svg>'))
    cards.append(f'''<section class="card c10"><div class="blob" style="width:380px;height:380px;background:#a78bfa;top:-100px;left:-120px;opacity:.6"></div>
<div class="inner"><div class="kicker">Your {'listening' if music else 'viewing'} personality</div><h1>{e(ptitle)}.</h1><p>{e(pdesc)}</p></div></section>''')
    first = s["top_artists"] if music else s["top_shows"]
    summ = "".join(f"<li>{e(a)}</li>" for a, _ in first[:5])
    big = f'{s["total"] // 60:,}' if music else hrs(s["total"])
    cards.append(f'''<section class="card c2"><div class="inner"><div class="kicker">{e(name)} · {year}</div>
<div class="summary"><div><h3>{'Top artists' if music else 'Top shows'}</h3><ol>{summ}</ol></div>
<div><h3>Personality</h3><ol><li>{e(ptitle)}</li></ol><h3 style="margin-top:12px">Peak hour</h3><ol><li>{hour_label(peak)}</li></ol></div>
<div class="wide"><span>{'Minutes' if music else 'Hours'}<b>{big}</b></span><span>Days<b>{s["days"]}</b></span></div></div></div></section>''')

    div = 60 if music else 3600
    hh = s["hours"][8:] + s["hours"][:2]
    hl = ["8a", "", "", "", "12p", "", "", "", "", "", "6p", "", "", "", "", "", "12a", ""]
    pk = peak - 8 if peak >= 8 else peak + 16
    charts = (f"bars2('hours',{json.dumps(hl)},{json.dumps(hh)},{{color:'#c4b5fd',hiColor:'#fde68a',gap:3,hi:[{pk}],dim:.5}});\n"
              f"bars2('months',{json.dumps(MON)},{json.dumps([round(m / div, 1) for m in s['months']])},{{color:'#0b0b0f',hiColor:'#0b0b0f',dim:.35,hi:[{pm}],valLabel:v=>Math.round(v)+' {'min' if music else 'hrs'}'}});\n")
    if len(yrs) > 1:
        charts += (f"bars2('years',{json.dumps([chr(39) + str(y)[2:] for y in yrs])},{json.dumps([round(s['by_year'][y] / div) for y in yrs])},"
                   f"{{color:'#0b0b0f',hiColor:'#0b0b0f',dim:.35,hi:[{len(yrs) - 1}],valLabel:v=>v.toLocaleString()}});\n")
    title = f"{name}'s {year} {'in Music' if music else 'on Screen'}"
    return (HEAD.replace("__TITLE__", e(title)) + '<main class="deck" id="deck">\n' + "\n".join(cards)
            + "\n</main>\n" + FOOT.replace("__CHARTS__", charts))

def main():
    p = argparse.ArgumentParser(description="Plex Wrapped from Tautulli history")
    p.add_argument("--url", help="Tautulli base URL, e.g. http://192.168.1.10:8181")
    p.add_argument("--apikey", help="Tautulli API key")
    p.add_argument("--json", help="read a saved get_history JSON instead of calling the API")
    p.add_argument("--year", type=int, default=dt.date.today().year)
    p.add_argument("--users", help="comma list of usernames or friendly names (default: everyone)")
    p.add_argument("--music", action="store_true", help="music recap instead of TV/movies")
    p.add_argument("--exclude-artists", default="", help='comma list, e.g. "Enya,White Noise"')
    p.add_argument("--night-cutoff", type=int, help="music only: drop plays from this hour (0-23) until 5 AM, e.g. 22 for sleep playlists")
    p.add_argument("--tz", help="IANA time zone, e.g. America/Chicago (default: this machine's)")
    p.add_argument("--out", default="wrapped")
    a = p.parse_args()
    if not a.json and not (a.url and a.apikey):
        p.error("give --url and --apikey, or --json")
    rows = clean(load(a))
    want = {u.strip().lower() for u in a.users.split(",")} if a.users else None
    by_user = defaultdict(list)
    for r in rows:
        name = r.get("friendly_name") or r.get("user") or "Unknown"
        if want and name.lower() not in want and str(r.get("user", "")).lower() not in want:
            continue
        by_user[name].append(r)
    os.makedirs(a.out, exist_ok=True)
    for name, rs in sorted(by_user.items()):
        s = (music_stats(rs, a.year, a.tz, a.exclude_artists.split(","), a.night_cutoff) if a.music
             else video_stats(rs, a.year, a.tz))
        if not s:
            continue
        fn = os.path.join(a.out, re.sub(r"[^\w.-]+", "_", name) + ("_music" if a.music else "") + ".html")
        open(fn, "w", encoding="utf-8").write(build(name, s, a.year, a.music))
        print(f"wrote {fn}  ({hrs(s['total'])} hrs)")

HEAD = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>__TITLE__</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo+Black&family=Inter:wght@400;600;800&display=swap" rel="stylesheet">
<style>
  :root{--ink:#0b0b0f}
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{height:100%;background:#000;color:#fff;font-family:Inter,system-ui,sans-serif;overflow:hidden}
  .deck{position:fixed;inset:0;display:flex;overflow-x:auto;overflow-y:hidden;scroll-snap-type:x mandatory;scrollbar-width:none;-webkit-overflow-scrolling:touch}
  .deck::-webkit-scrollbar{display:none}
  .card{flex:0 0 100%;min-width:0;height:100%;scroll-snap-align:start;scroll-snap-stop:always;position:relative;overflow:hidden;display:flex;justify-content:center}
  .inner{width:100%;max-width:480px;height:100%;padding:calc(64px + env(safe-area-inset-top)) 28px calc(96px + env(safe-area-inset-bottom));display:flex;flex-direction:column;justify-content:center;gap:18px;position:relative;z-index:2}
  .kicker{font-weight:800;font-size:13px;letter-spacing:.14em;text-transform:uppercase;opacity:.85}
  h1,h2,.big{font-family:"Archivo Black",Inter,sans-serif;line-height:.95;letter-spacing:-.01em}
  h1{font-size:clamp(44px,13vw,72px)}
  h2{font-size:clamp(30px,8.5vw,44px)}
  .big{font-size:clamp(72px,24vw,128px)}
  p{font-size:18px;line-height:1.4;font-weight:600}
  .muted{opacity:.75;font-weight:400;font-size:15px}
  ol.rank{list-style:none;display:flex;flex-direction:column;gap:12px}
  ol.rank li{display:flex;align-items:center;gap:14px;font-weight:800;font-size:20px}
  ol.rank .n{font-family:"Archivo Black";font-size:30px;min-width:34px;flex:none}
  ol.rank .t{flex:1;min-width:0}
  ol.rank .t small{display:block;font-weight:400;font-size:14px;opacity:.8;margin-top:2px}
  ol.rank .c{font-weight:600;font-size:14px;opacity:.85;flex:none}
  .pill{display:inline-block;padding:6px 12px;border-radius:999px;background:rgba(0,0,0,.25);font-weight:800;font-size:13px}
  svg text{font-family:Inter;font-weight:600}
  .blob{position:absolute;border-radius:50%;filter:blur(2px);z-index:1}
  /* palettes */
  .c1{background:#1e1b4b}.c2{background:#14f195;color:var(--ink)}.c3{background:#ff4f9a;color:var(--ink)}
  .c4{background:#0f172a}.c5{background:#3b1d70}.c6{background:#ffb627;color:var(--ink)}
  .c7{background:#2563eb}.c8{background:#d6ff3f;color:var(--ink)}.c9{background:#ff6b35;color:var(--ink)}
  .c10{background:#111827}.c11{background:#7c3aed}.c12{background:#06b6d4;color:var(--ink)}
  .c13{background:#f43f5e}.c14{background:#14f195;color:var(--ink)}.c15{background:#0b0b0f}.c16{background:#ff4f9a;color:var(--ink)}.c17{background:#1e3a8a}.c18{background:#d6ff3f;color:var(--ink)}.c19{background:#3b1d70}
  /* chrome */
  .bars{position:fixed;top:calc(12px + env(safe-area-inset-top));left:50%;transform:translateX(-50%);width:min(440px,calc(100% - 32px));display:flex;gap:4px;z-index:10}
  .bars span{flex:1;height:3px;border-radius:2px;background:rgba(255,255,255,.3);overflow:hidden}
  .bars span i{display:block;height:100%;width:0;background:#fff;transition:width .3s}
  .nav{position:fixed;bottom:calc(20px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);display:flex;gap:12px;z-index:10}
  .nav button{appearance:none;border:0;border-radius:999px;padding:12px 20px;font:800 14px Inter;background:rgba(0,0,0,.55);color:#fff;backdrop-filter:blur(8px);cursor:pointer;white-space:nowrap}
  .nav button:disabled{opacity:.3}
  .tap{position:fixed;top:60px;bottom:90px;width:30%;z-index:5}
  .tap.l{left:0}.tap.r{right:0}
  .summary{background:#14f195;color:var(--ink);border-radius:20px;padding:22px;display:grid;grid-template-columns:1fr 1fr;gap:16px 14px}
  .summary h3{font:800 12px Inter;letter-spacing:.12em;text-transform:uppercase;margin-bottom:6px;opacity:.7}
  .summary li{list-style:none;font-weight:800;font-size:14px;line-height:1.35}
  .summary .wide{grid-column:1/-1;display:flex;justify-content:space-between;align-items:end;border-top:2px solid rgba(0,0,0,.15);padding-top:12px}
  .summary .wide b{font-family:"Archivo Black";font-size:28px;display:block}
  @media (prefers-reduced-motion:no-preference){
    .card .inner>*{opacity:0;transform:translateY(16px);transition:opacity .5s,transform .5s}
    .card.on .inner>*{opacity:1;transform:none}
    .card.on .inner>*:nth-child(2){transition-delay:.12s}
    .card.on .inner>*:nth-child(3){transition-delay:.24s}
    .card.on .inner>*:nth-child(4){transition-delay:.36s}
    .card.on .inner>*:nth-child(5){transition-delay:.48s}
  }
</style>
</head>
<body>
<div class="bars" id="bars"></div>
<div class="tap l" id="tapL" aria-hidden="true"></div>
<div class="tap r" id="tapR" aria-hidden="true"></div>

'''
FOOT = r'''

<div class="nav">
  <button id="prev" type="button" aria-label="Previous card">← Back</button>
  <button id="next" type="button" aria-label="Next card">Next →</button>
</div>

<script>
(function(){
  const deck=document.getElementById('deck');
  const cards=[...deck.querySelectorAll('.card')];
  const bars=document.getElementById('bars');
  cards.forEach(()=>{const s=document.createElement('span');s.appendChild(document.createElement('i'));bars.appendChild(s)});
  const fills=[...bars.querySelectorAll('i')];
  let idx=0;
  function go(i){i=Math.max(0,Math.min(cards.length-1,i));cards[i].scrollIntoView({behavior:'smooth',inline:'start',block:'nearest'})}
  function update(i){
    idx=i;
    fills.forEach((f,k)=>f.style.width=k<=i?'100%':'0');
    cards.forEach((c,k)=>c.classList.toggle('on',k===i));
    document.getElementById('prev').disabled=i===0;
    document.getElementById('next').textContent=i===cards.length-1?'Replay ↺':'Next →';
  }
  const io=new IntersectionObserver(es=>{es.forEach(e=>{if(e.isIntersecting&&e.intersectionRatio>.6)update(cards.indexOf(e.target))})},{root:deck,threshold:[.6]});
  cards.forEach(c=>io.observe(c));
  document.getElementById('prev').onclick=()=>go(idx-1);
  document.getElementById('next').onclick=()=>go(idx===cards.length-1?0:idx+1);
  document.getElementById('tapL').onclick=()=>go(idx-1);
  document.getElementById('tapR').onclick=()=>go(idx+1);
  addEventListener('keydown',e=>{if(e.key==='ArrowRight'||e.key===' '){e.preventDefault();go(idx+1)}if(e.key==='ArrowLeft'){e.preventDefault();go(idx-1)}});
  update(0);

  const NS='http://www.w3.org/2000/svg';
  function el(t,a,p){const n=document.createElementNS(NS,t);for(const k in a)n.setAttribute(k,a[k]);p.appendChild(n);return n}
  function bars2(id,labels,vals,opt){
    const s=document.getElementById(id),W=340,H=+s.getAttribute('viewBox').split(' ')[3],top=22,bot=22;
    const n=vals.length,gap=opt.gap??6,bw=(W-gap*(n-1))/n,max=Math.max(...vals);
    vals.forEach((v,i)=>{
      const h=Math.max(2,(H-top-bot)*v/max),x=i*(bw+gap),y=H-bot-h;
      const hi=opt.hi&&opt.hi.includes(i);
      el('rect',{x,y,width:bw,height:h,rx:Math.min(4,bw/3),fill:hi?opt.hiColor:opt.color,opacity:hi?1:opt.dim??.55},s);
      if(labels[i])el('text',{x:i===0?x:x+bw/2,y:H-6,'text-anchor':i===0?'start':'middle','font-size':opt.fs||11,fill:'currentColor',opacity:.85},s).textContent=labels[i];
      if(hi&&opt.valLabel)el('text',{x:x+bw/2,y:y-6,'text-anchor':'middle','font-size':12,'font-weight':800,fill:'currentColor'},s).textContent=opt.valLabel(v);
    });
  }
  __CHARTS__})();
</script>
</body>
</html>
'''

if __name__ == "__main__":
    main()
