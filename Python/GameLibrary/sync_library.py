#!/usr/bin/env python3
"""Game Library Hub - account sync (Python 3.8+, no extra packages).

Fetches the games you OWN from your store accounts (not just what is installed)
and writes library.json. Load that file in the app via  Sync > Load library.json.

SOURCES
  Steam      Your full owned library + playtime, straight from Steam's web service.
               python sync_library.py --steam YOUR_STEAMID_OR_VANITY [--steam-key KEY]
             Your Steam profile > Game details must be set to Public.
  Epic/GOG/Amazon
             Log in ONCE to each store inside the free Heroic Games Launcher
             (heroicgameslauncher.com). Heroic downloads your full owned library
             from each store account; this script reads it. Epic is also read via
             the Legendary CLI if you have it.
  Xbox/Microsoft Store
             Free key from https://xbl.io  ->  --xbl-key KEY  (games you've played).
  Legacy Games / Stove / Manual
             No public account API exists. Add them by folder or text file:
               --scan "Stove=D:\\STOVE"   --list "Legacy Games=legacy.txt"
  --local    Also include installed games found on this PC (off by default).

Every source prints how many games it found, or why it found none.
"""
import argparse, glob, json, os, re, subprocess, sys, urllib.request
import xml.etree.ElementTree as ET

games = {}
report = []

def add(title, platform, hours=0, path=""):
    title = (title or "").strip()
    if not title:
        return
    g = games.setdefault((title.lower(), platform), {"title": title, "platform": platform, "hours": 0, "path": path})
    g["hours"] = max(g["hours"], round(float(hours or 0), 1))

def src(name):
    def deco(fn):
        def run(*a, **k):
            before = len(games)
            try:
                fn(*a, **k)
                n = len(games) - before
                report.append((name, n, "" if n else "found 0 games (see notes above)"))
            except Exception as e:
                report.append((name, 0, f"FAILED: {e}"))
        return run
    return deco

def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **(headers or {})})
    return urllib.request.urlopen(req, timeout=40).read()

# ---------- Steam (web) ----------
@src("Steam (account)")
def steam(who, key=None):
    if not who:
        raise RuntimeError("pass --steam YOUR_STEAMID_OR_VANITY")
    if key and who.isdigit():
        d = json.loads(get("https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
                           f"?key={key}&steamid={who}&include_appinfo=1&include_played_free_games=1&format=json"))
        for g in d["response"].get("games", []):
            add(g["name"], "Steam", g.get("playtime_forever", 0) / 60)
        if not d["response"].get("games"):
            print("Steam: API returned no games - is 'Game details' public?")
        return
    base = f"https://steamcommunity.com/{'profiles' if who.isdigit() else 'id'}/{who}/games?tab=all&xml=1"
    root = ET.fromstring(get(base))
    if root.tag != "gamesList":
        raise RuntimeError("profile not found or private (set Game details to Public)")
    for g in root.iter("game"):
        h = (g.findtext("hoursOnRecord") or "0").replace(",", "")
        add(g.findtext("name"), "Steam", h)

# ---------- Heroic caches: Epic / GOG / Amazon owned libraries ----------
def heroic_dirs():
    return [os.path.expandvars(r"%APPDATA%\heroic"), os.path.expanduser("~/.config/heroic"),
            os.path.expanduser("~/Library/Application Support/heroic"),
            os.path.expanduser("~/.var/app/com.heroicgameslauncher.hgl/config/heroic")]

def walk(o, platform):
    if isinstance(o, dict):
        t = o.get("title") or o.get("app_title")
        if isinstance(t, str) and (o.get("app_name") or o.get("appName") or o.get("id")):
            if not o.get("is_dlc") and not o.get("isDLC"):
                add(t, platform)
        for v in o.values():
            walk(v, platform)
    elif isinstance(o, list):
        for v in o:
            walk(v, platform)

@src("Epic / GOG / Amazon (via Heroic)")
def heroic():
    files = {"legendary_library.json": "Epic Games", "gog_library.json": "GOG", "nile_library.json": "Amazon Games"}
    seen = False
    for d in heroic_dirs():
        for fn, plat in files.items():
            p = os.path.join(d, "store_cache", fn)
            if os.path.isfile(p):
                seen = True
                walk(json.load(open(p, encoding="utf-8")), plat)
    if not seen:
        print("Heroic: no library cache found. Install Heroic, log in to Epic/GOG/Amazon, "
              "open each Library once, close Heroic, then run this again.")

@src("Epic (Legendary CLI)")
def legendary():
    try:
        out = subprocess.run(["legendary", "list", "--json"], capture_output=True, text=True, timeout=120).stdout
    except FileNotFoundError:
        print("Legendary CLI not installed - skipping (optional).")
        return
    walk(json.loads(out or "[]"), "Epic Games")

# ---------- Xbox ----------
@src("Xbox / Microsoft Store (OpenXBL)")
def xbox(key):
    if not key:
        raise RuntimeError("pass --xbl-key (free key from xbl.io)")
    d = json.loads(get("https://xbl.io/api/v2/player/titleHistory", {"X-Authorization": key}))
    for t in d.get("titles", []):
        if t.get("type", "Game") in ("Game", "") and t.get("name"):
            add(t["name"], "Microsoft Store")

# ---------- Folders / lists (Legacy Games, Stove, Manual) ----------
def scan(platform, folder):
    if not os.path.isdir(folder):
        raise RuntimeError(f"folder not found: {folder}")
    for n in sorted(os.listdir(folder)):
        if os.path.isdir(os.path.join(folder, n)):
            add(n, platform, path=os.path.join(folder, n))

def from_list(platform, file):
    for line in open(file, encoding="utf-8"):
        add(line.strip(), platform)

# ---------- Optional: installed games on this PC ----------
@src("Installed on this PC (--local)")
def local():
    roots = [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]
    for r in roots:
        for f in glob.glob(os.path.join(r, "steamapps", "appmanifest_*.acf")):
            m = re.search(r'"name"\s+"(.+?)"', open(f, encoding="utf-8", errors="ignore").read())
            if m and not re.search(r"Steamworks|Redistributable|Proton", m.group(1)):
                add(m.group(1), "Steam")
    for f in glob.glob(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests\*.item"):
        try:
            add(json.load(open(f, encoding="utf-8")).get("DisplayName"), "Epic Games")
        except Exception:
            pass

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--steam", default=os.environ.get("STEAM_ID"))
    ap.add_argument("--steam-key", default=os.environ.get("STEAM_API_KEY"))
    ap.add_argument("--xbl-key", default=os.environ.get("XBL_API_KEY"))
    ap.add_argument("--scan", action="append", default=[], help='"Platform=C:\\folder"')
    ap.add_argument("--list", action="append", default=[], help='"Platform=titles.txt"')
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--out", default="library.json")
    a = ap.parse_args()

    if not a.steam:
        a.steam = input("Steam ID (17 digits) or profile name - Enter to skip: ").strip() or None
    if a.steam and not a.steam_key:
        a.steam_key = input("Steam API key (optional, Enter to skip): ").strip() or None
    steam(a.steam, a.steam_key) if a.steam else report.append(("Steam (account)", 0, "skipped - no Steam ID given"))
    heroic()
    legendary()
    if a.xbl_key:
        xbox(a.xbl_key)
    for s in a.scan:
        p, _, f = s.partition("=")
        src(f"Folder: {p}")(scan)(p.strip(), f.strip())
    for s in a.list:
        p, _, f = s.partition("=")
        src(f"List: {p}")(from_list)(p.strip(), f.strip())
    if a.local:
        local()

    out = sorted(games.values(), key=lambda g: (g["platform"], g["title"].lower()))
    json.dump({"games": out}, open(a.out, "w", encoding="utf-8"), indent=2)
    print("\nSummary")
    for name, n, note in report:
        print(f"  {name:38} {n:5}  {note}")
    print(f"\nWrote {len(out)} games to {os.path.abspath(a.out)}")