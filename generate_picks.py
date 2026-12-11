# ==============================================================================
# TIMS NHL HOCKEY CHALLENGE — COLAB ANALYZER + ZERO-JS CLICKABLE IPHONE WEB APP
# (Underlying Statistical & Ensemble Scoring Engine Locked / Untouched)
# ==============================================================================

import os
import io
import re
import math
import html
import base64
import asyncio
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urljoin
from zoneinfo import ZoneInfo
import nest_asyncio
import requests
import pandas as pd
from bs4 import BeautifulSoup
from rapidfuzz import process, fuzz
from playwright.async_api import async_playwright

nest_asyncio.apply()

try:
    from google.colab import userdata, files
    from IPython.display import display, HTML
    IN_COLAB = True
except ImportError:
    IN_COLAB = False

# ==============================================================================
# 1. CONFIGURATION
# ==============================================================================
ODDS_API_KEY = ""
if IN_COLAB:
    try:
        ODDS_API_KEY = userdata.get("ODDS_API_KEY") or ""
    except Exception:
        pass
if not ODDS_API_KEY:
    ODDS_API_KEY = os.getenv("ODDS_API_KEY", "YOUR_THE_ODDS_API_KEY")

NHL_SEASON = "20262027"
MONEYPUCK_SEASON = "2026"  # 2026-2027 regular season key on MoneyPuck
LOCAL_TZ = ZoneInfo("America/Toronto")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}

_IMAGE_CACHE: dict[str, str] = {}


def normalize_name(name: str) -> str:
    if not isinstance(name, str):
        return ""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("utf-8")
    text = re.sub(r"[^a-zA-Z\s]", "", text).lower().strip()
    return re.sub(r"\s+", " ", text)


def get_col(df: pd.DataFrame, *candidates: str, default: float = 0.0) -> pd.Series:
    lower_map = {c.lower(): c for c in df.columns}
    for cand in candidates:
        if cand in df.columns:
            return pd.to_numeric(df[cand], errors="coerce").fillna(default)
        if cand.lower() in lower_map:
            return pd.to_numeric(df[lower_map[cand.lower()]], errors="coerce").fillna(default)
    return pd.Series([default] * len(df), index=df.index, dtype="float64")


def safe_read_html(html_str: str) -> list[pd.DataFrame]:
    if not html_str or "<table" not in html_str.lower():
        return []
    try:
        return pd.read_html(io.StringIO(html_str))
    except ValueError:
        return []


def make_svg_data_uri(svg_str: str) -> str:
    b64 = base64.b64encode(svg_str.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def fetch_image_as_data_uri(url: str, fallback_svg: str) -> str:
    if not url:
        return make_svg_data_uri(fallback_svg)
    if url in _IMAGE_CACHE:
        return _IMAGE_CACHE[url]

    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.ok and len(r.content) > 200:
            ctype = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if not ctype or "octet-stream" in ctype:
                ctype = "image/svg+xml" if url.lower().endswith(".svg") else "image/png"
            if "svg" in ctype or b"<svg" in r.content[:300]:
                ctype = "image/svg+xml"
            b64 = base64.b64encode(r.content).decode("ascii")
            uri = f"data:{ctype};base64,{b64}"
            _IMAGE_CACHE[url] = uri
            return uri
    except Exception:
        pass

    fallback_uri = make_svg_data_uri(fallback_svg)
    _IMAGE_CACHE[url] = fallback_uri
    return fallback_uri


def player_initials_svg(full_name: str) -> str:
    parts = [p for p in str(full_name).split() if p]
    initials = ((parts[0][0] + parts[-1][0]) if len(parts) >= 2 else (parts[0][:2] if parts else "NH")).upper()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120" viewBox="0 0 120 120">'
        '<circle cx="60" cy="60" r="60" fill="#374151"/>'
        f'<text x="60" y="68" fill="#F9FAFB" font-family="Arial,sans-serif" font-weight="800" '
        f'font-size="38" text-anchor="middle">{html.escape(initials)}</text></svg>'
    )


def team_abbrev_svg(team_code: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48">'
        '<circle cx="24" cy="24" r="23" fill="#0D2240" stroke="#FFFFFF" stroke-width="2"/>'
        f'<text x="24" y="29" fill="#FFFFFF" font-family="Arial,sans-serif" font-weight="800" '
        f'font-size="14" text-anchor="middle">{html.escape(team_code[:3])}</text></svg>'
    )


# ==============================================================================
# 2. DATA LAYER A: HEADLESS BROWSER (--with-deps) + DIRECT API + NHL FALLBACK
# ==============================================================================
def try_direct_js_api_discovery() -> pd.DataFrame:
    base_url = "https://hockeychallengehelper.com/"
    try:
        r = requests.get(base_url, headers=HEADERS, timeout=12)
        if not r.ok:
            return pd.DataFrame()
        soup = BeautifulSoup(r.text, "lxml")
        scripts = [urljoin(base_url, s["src"]) for s in soup.find_all("script", src=True)]
        candidate_urls = set()
        for s_url in scripts[:5]:
            js_text = requests.get(s_url, headers=HEADERS, timeout=12).text
            for match in re.findall(r'https?://[^\s"\'`<>]+', js_text):
                if any(k in match.lower() for k in ["api", "picks", "players", "challenge", "tier", "supabase", "firebase"]):
                    if not any(bad in match.lower() for bad in ["google", "facebook", "reactjs", "w3.org", "github"]):
                        candidate_urls.add(match.rstrip(".,;)"))
        for api_u in candidate_urls:
            try:
                ar = requests.get(api_u, headers=HEADERS, timeout=8)
                if ar.ok and "application/json" in ar.headers.get("Content-Type", ""):
                    payload = ar.json()
                    items = payload if isinstance(payload, list) else payload.get("players") or payload.get("picks") or payload.get("data")
                    if isinstance(items, list) and len(items) >= 6 and isinstance(items[0], dict):
                        df = pd.DataFrame(items)
                        lower_cols = {c.lower(): c for c in df.columns}
                        name_c = lower_cols.get("name") or lower_cols.get("player") or lower_cols.get("fullname")
                        tier_c = lower_cols.get("tier") or lower_cols.get("list") or lower_cols.get("pick") or lower_cols.get("group")
                        if name_c and tier_c:
                            out = pd.DataFrame({
                                "Name": df[name_c].astype(str),
                                "Tier": pd.to_numeric(df[tier_c], errors="coerce").fillna(1).astype(int),
                                "EV Line": df[lower_cols["ev line"]] if "ev line" in lower_cols else "",
                                "PP Line": df[lower_cols["pp line"]] if "pp line" in lower_cols else "",
                            })
                            return out[out["Tier"].isin([1, 2, 3])].reset_index(drop=True)
            except Exception:
                continue
    except Exception:
        pass
    return pd.DataFrame()


async def _render_and_scrape_helper() -> tuple[list[pd.DataFrame], list[str], str]:
    main_html, hist_html, sb_html = "", "", ""
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--single-process",
                ],
            )
            context = await browser.new_context(user_agent=HEADERS["User-Agent"])
            page = await context.new_page()

            try:
                await page.goto("https://hockeychallengehelper.com/", wait_until="networkidle", timeout=30000)
                await page.wait_for_selector("table", timeout=12000)
                await page.wait_for_timeout(1500)  # Let all 3 tier tables finish hydrating
                main_html = await page.content()
            except Exception as e:
                print(f"ℹ️ Main table render note: {e}")
                main_html = await page.content()

            try:
                await page.goto("https://hockeychallengehelper.com/scoreboard", wait_until="networkidle", timeout=20000)
                await page.wait_for_timeout(1500)
                sb_html = await page.content()
            except Exception:
                pass

            try:
                await page.goto("https://hockeychallengehelper.com/history", wait_until="networkidle", timeout=20000)
                await page.wait_for_timeout(1500)
                hist_html = await page.content()
            except Exception:
                pass

            await browser.close()
    except Exception as exc:
        print(f"⚠️ Headless browser launch skipped ({exc.__class__.__name__}) — trying direct API / NHL fallback.")

    full_names = []
    for tbl in safe_read_html(hist_html)[:3]:
        if "Name" in tbl.columns:
            full_names.extend(tbl["Name"].dropna().astype(str).tolist())

    return safe_read_html(main_html), full_names, sb_html


def parse_scoreboard_lists(sb_html: str) -> pd.DataFrame:
    if not sb_html:
        return pd.DataFrame()
    soup = BeautifulSoup(sb_html, "lxml")
    rows = []
    current_tier = None
    for el in soup.find_all(["h1", "h2", "h3", "h4", "div", "li", "p", "span"]):
        txt = el.get_text(" ", strip=True)
        m = re.match(r"^(?:List|Pick\s*#?)\s*([123])$", txt, re.IGNORECASE)
        if m:
            current_tier = int(m.group(1))
            continue
        if current_tier and "Available Times" in txt and len(txt) < 140:
            p_name = txt.split("Available Times")[0].strip(" :-•*")
            if 3 < len(p_name) < 35:
                rows.append({"Name": p_name, "Tier": current_tier, "EV Line": "", "PP Line": ""})
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(subset=["Name", "Tier"]).reset_index(drop=True)


def build_nhl_schedule_fallback_tiers(matchups: dict, mp_skaters: pd.DataFrame) -> pd.DataFrame:
    playing_teams = set(matchups.keys())
    sk = mp_skaters[
        (mp_skaters["team"].isin(playing_teams))
        & (mp_skaters["position"] != "G")
        & (mp_skaters["games_played"] >= 2)
    ].copy()
    sk["gpg"] = get_col(sk, "I_F_goals") / get_col(sk, "games_played", default=1).clip(lower=1)
    sk["rank_score"] = (0.65 * sk["gpg"]) + (0.35 * sk["ixG_per_game"])
    sk = sk.sort_values("rank_score", ascending=False).head(30).reset_index(drop=True)

    n = len(sk)
    c1 = max(3, n // 3)
    c2 = max(6, (2 * n) // 3)

    rows = []
    for idx, r in sk.iterrows():
        tier = 1 if idx < c1 else (2 if idx < c2 else 3)
        rows.append({
            "Name": r["name"],
            "Full_Name": r["name"],
            "norm_name": normalize_name(r["name"]),
            "Tier": tier,
            "EV Line": "",
            "PP Line": "",
            "Source": "NHL_FALLBACK",
        })
    return pd.DataFrame(rows)


def scrape_tims_tiers(matchups: dict, mp_skaters: pd.DataFrame, nhl_dir: pd.DataFrame) -> pd.DataFrame:
    tables, full_names, sb_html = asyncio.get_event_loop().run_until_complete(_render_and_scrape_helper())

    sb_df = parse_scoreboard_lists(sb_html)
    if not sb_df.empty:
        full_names.extend(sb_df["Name"].tolist())

    tier_frames = []
    tier_num = 1
    for tbl in tables:
        cols_str = " ".join(str(c) for c in tbl.columns)
        if "Name" in tbl.columns and any(k in cols_str for k in ["GP", "G", "Shots", "EV Line", "Goals"]):
            df = tbl.copy()
            df["Tier"] = tier_num
            tier_frames.append(df)
            tier_num += 1
            if tier_num > 3:
                break

    if tier_frames:
        print("✅ Loaded live 3-tier options from hockeychallengehelper.com!")
        combined = pd.concat(tier_frames, ignore_index=True)
        # If Tier 3 table hadn't hydrated completely on main page, merge missing Tier 3 rows from scoreboard
        if not sb_df.empty:
            for t_check in [1, 2, 3]:
                if (combined["Tier"] == t_check).sum() < 3:
                    extra_sb = sb_df[sb_df["Tier"] == t_check]
                    if not extra_sb.empty:
                        combined = pd.concat([combined, extra_sb], ignore_index=True)
    elif not sb_df.empty:
        print("✅ Loaded live 3-tier options from hockeychallengehelper.com/scoreboard!")
        combined = sb_df.copy()
    else:
        direct_df = try_direct_js_api_discovery()
        if not direct_df.empty:
            print("✅ Loaded live 3-tier options via direct helper JSON API!")
            combined = direct_df
        else:
            print("⚠️ Community helper tables unavailable — building Tiers 1/2/3 directly from tonight's active NHL rosters.")
            return build_nhl_schedule_fallback_tiers(matchups, mp_skaters)

    active_pool = nhl_dir[nhl_dir["teamAbbrev"].isin(set(matchups.keys()))] if not nhl_dir.empty else pd.DataFrame()

    def resolve_full_name(raw_name: str) -> str:
        clean = re.sub(r"^[A-Z]{2,3}\s+logo\s+", "", str(raw_name), flags=re.IGNORECASE)
        clean = re.sub(r"\s*\(.*?\)", "", clean).strip()
        parts = clean.replace(".", "").split()
        if len(parts) >= 2 and len(parts[0]) == 1:
            initial = parts[0].lower()
            last = normalize_name(" ".join(parts[1:]))
            for fn in full_names:
                fn_norm = normalize_name(fn)
                if fn_norm.startswith(initial) and fn_norm.endswith(last):
                    return fn
            if not active_pool.empty:
                for _, p_row in active_pool.iterrows():
                    nhl_n = str(p_row["name"])
                    nhl_norm = str(p_row["norm_name"])
                    if nhl_norm.startswith(initial) and nhl_norm.endswith(last):
                        return nhl_n
        return clean

    combined["Full_Name"] = combined["Name"].apply(resolve_full_name)
    combined["norm_name"] = combined["Full_Name"].apply(normalize_name)
    combined = combined.drop_duplicates(subset=["Tier", "norm_name"]).reset_index(drop=True)
    combined["Source"] = "HELPER_LIVE"
    return combined


# ==============================================================================
# 3. DATA LAYER B: THE ODDS API (ANYTIME GOALSCORER + SOG PROPS)
# ==============================================================================
def american_to_prob(odds: float) -> float:
    return (100.0 / (odds + 100.0)) if odds > 0 else (abs(odds) / (abs(odds) + 100.0))


def fetch_odds_api_props(api_key: str) -> pd.DataFrame:
    empty_cols = ["norm_name", "market_goal_prob", "best_american_odds", "sog_line"]
    if not api_key or api_key == "YOUR_THE_ODDS_API_KEY":
        print("ℹ️ No Odds API key configured — using full NHL + MoneyPuck + DailyFaceoff advanced model.")
        return pd.DataFrame(columns=empty_cols)

    try:
        ev_resp = requests.get(
            "https://api.the-odds-api.com/v4/sports/icehockey_nhl/events",
            params={"apiKey": api_key},
            timeout=15,
        )
        ev_resp.raise_for_status()
        events = ev_resp.json()
    except Exception as exc:
        print(f"⚠️ Odds API warning: {exc}")
        return pd.DataFrame(columns=empty_cols)

    now_utc = datetime.now(timezone.utc)
    todays_events = [
        ev for ev in events
        if -2.0 <= (datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00")) - now_utc).total_seconds() / 3600.0 <= 22.0
    ]

    player_odds, player_sog = {}, {}
    for ev in todays_events:
        r = requests.get(
            f"https://api.the-odds-api.com/v4/sports/icehockey_nhl/events/{ev['id']}/odds",
            params={
                "apiKey": api_key,
                "regions": "us",
                "markets": "player_goal_scorer_anytime,player_shots_on_goal",
                "oddsFormat": "american",
            },
            timeout=15,
        )
        if not r.ok:
            continue
        for book in r.json().get("bookmakers", []):
            for market in book.get("markets", []):
                mkey = market.get("key")
                for out in market.get("outcomes", []):
                    p_name = out.get("description") or out.get("name", "")
                    side = str(out.get("name", "")).lower()
                    price = out.get("price")
                    if mkey == "player_goal_scorer_anytime" and side != "no" and price is not None:
                        player_odds.setdefault(normalize_name(p_name), []).append(price)
                    elif mkey == "player_shots_on_goal" and side == "over" and out.get("point"):
                        player_sog.setdefault(normalize_name(p_name), []).append(float(out["point"]))

    rows = []
    for norm, prices in player_odds.items():
        raw_probs = [american_to_prob(p) for p in prices]
        fair_prob = (sum(raw_probs) / len(raw_probs)) * 0.935
        sogs = player_sog.get(norm, [])
        rows.append({
            "norm_name": norm,
            "market_goal_prob": round(fair_prob, 4),
            "best_american_odds": int(max(prices)),
            "sog_line": round(sum(sogs) / len(sogs), 1) if sogs else None,
        })
    return pd.DataFrame(rows)


# ==============================================================================
# 4. DATA LAYER C: MONEYPUCK 2026-2027 ADVANCED STATS
# ==============================================================================
def fetch_moneypuck_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    base = f"https://moneypuck.com/moneypuck/playerData/seasonSummary/{MONEYPUCK_SEASON}/regular"
    mp_team_fix = {"S.J": "SJS", "L.A": "LAK", "N.J": "NJD", "T.B": "TBL"}

    sk = pd.read_csv(io.BytesIO(requests.get(f"{base}/skaters.csv", headers=HEADERS, timeout=25).content))
    sk["team"] = sk["team"].replace(mp_team_fix)
    sk["norm_name"] = sk["name"].apply(normalize_name)

    sk_all = sk[sk["situation"] == "all"].copy()
    gp_s = get_col(sk_all, "games_played", default=1).clip(lower=1)
    toi_sec_s = get_col(sk_all, "icetime", "iceTime", default=600)
    ixg_s = get_col(sk_all, "I_F_xGoals")
    goals_s = get_col(sk_all, "I_F_goals")
    sog_s = get_col(sk_all, "I_F_shotsOnGoal").clip(lower=1)
    hd_shots_s = get_col(sk_all, "I_F_highDangerShots")

    sk_all["ixG_per_game"] = ixg_s / gp_s
    sk_all["ixG_per_60"] = ixg_s / (toi_sec_s / 3600.0).clip(lower=0.5)
    sk_all["hd_shots_pg"] = hd_shots_s / gp_s
    sk_all["expected_sh_pct"] = (ixg_s / sog_s) * 100.0
    sk_all["actual_sh_pct_mp"] = (goals_s / sog_s) * 100.0

    sk_pp = sk[sk["situation"] == "5on4"].copy()
    if not sk_pp.empty:
        pp_gp = get_col(sk_pp, "games_played", default=1).clip(lower=1)
        sk_pp["pp_toi_min_pg"] = (get_col(sk_pp, "icetime", "iceTime") / 60.0) / pp_gp
        sk_pp["pp_ixg_pg"] = get_col(sk_pp, "I_F_xGoals") / pp_gp
        pp_agg = sk_pp.sort_values("pp_toi_min_pg", ascending=False).drop_duplicates("norm_name")[
            ["norm_name", "pp_toi_min_pg", "pp_ixg_pg"]
        ]
        sk_all = pd.merge(sk_all, pp_agg, on="norm_name", how="left")
    else:
        sk_all["pp_toi_min_pg"] = 0.0
        sk_all["pp_ixg_pg"] = 0.0

    sk_all["pp_toi_min_pg"] = sk_all["pp_toi_min_pg"].fillna(0.0)
    sk_all["pp_ixg_pg"] = sk_all["pp_ixg_pg"].fillna(0.0)

    tm = pd.read_csv(io.BytesIO(requests.get(f"{base}/teams.csv", headers=HEADERS, timeout=20).content))
    tm["team"] = tm["team"].replace(mp_team_fix)

    t_5v5 = tm[tm["situation"] == "5on5"].copy()
    t_5v5["ev_xGA_per_60"] = get_col(t_5v5, "xGoalsAgainst") / (get_col(t_5v5, "iceTime", "icetime") / 3600.0).clip(lower=1)

    t_pk = tm[tm["situation"] == "4on5"].copy()
    t_pk["pk_xGA_per_60"] = get_col(t_pk, "xGoalsAgainst") / (get_col(t_pk, "iceTime", "icetime") / 3600.0).clip(lower=0.5)

    t_all = tm[tm["situation"] == "all"].copy()
    t_all["mp_team_gaa"] = get_col(t_all, "goalsAgainst") / (get_col(t_all, "iceTime", "icetime") / 3600.0).clip(lower=1)

    teams_merged = (
        t_5v5[["team", "ev_xGA_per_60"]]
        .merge(t_pk[["team", "pk_xGA_per_60"]], on="team", how="left")
        .merge(t_all[["team", "mp_team_gaa"]], on="team", how="left")
    )

    gl = pd.read_csv(io.BytesIO(requests.get(f"{base}/goalies.csv", headers=HEADERS, timeout=20).content))
    g_all = gl[gl["situation"] == "all"].copy()
    g_all["team"] = g_all["team"].replace(mp_team_fix)
    g_all["norm_name"] = g_all["name"].apply(normalize_name)

    g_toi_sec = get_col(g_all, "icetime", "iceTime", default=3600).clip(lower=600)
    g_hours = g_toi_sec / 3600.0
    g_xgoals = get_col(g_all, "xGoals")
    g_goals = get_col(g_all, "goals")
    g_ongoal = get_col(g_all, "ongoal").clip(lower=1)
    g_hd_shots = get_col(g_all, "highDangerShots").clip(lower=1)
    g_hd_goals = get_col(g_all, "highDangerGoals")

    g_all["icetime_sec"] = g_toi_sec
    g_all["gsax"] = g_xgoals - g_goals
    g_all["gsax_per_60"] = g_all["gsax"] / g_hours
    g_all["goalie_gaa"] = g_goals / g_hours
    g_all["goalie_sv_pct"] = (1.0 - (g_goals / g_ongoal)).clip(0.800, 0.960)
    g_all["hd_sv_pct"] = (1.0 - (g_hd_goals / g_hd_shots)).clip(0.600, 0.950)

    return sk_all, teams_merged, g_all


# ==============================================================================
# 5. DATA LAYER D: DAILYFACEOFF CONFIRMED / LIKELY STARTING GOALIES
# ==============================================================================
def scrape_confirmed_goalies(goalie_names_norm: list[str]) -> set[str]:
    active_starters = set()
    try:
        resp = requests.get("https://www.dailyfaceoff.com/starting-goalies", headers=HEADERS, timeout=15)
        if resp.ok:
            page_norm = normalize_name(BeautifulSoup(resp.text, "lxml").get_text(" ", strip=True))
            for g_norm in goalie_names_norm:
                if g_norm and len(g_norm) > 5 and g_norm in page_norm:
                    active_starters.add(g_norm)
    except Exception:
        pass
    return active_starters


# ==============================================================================
# 6. DATA LAYER E: NHL API (TEAM GAA, HEADSHOTS, SOG/G, SH%, TOI, L5/L10 LOGS)
# ==============================================================================
def fetch_nhl_directory_schedule_and_gaa(date_str: str) -> tuple[pd.DataFrame, dict, dict]:
    p_resp = requests.get(
        "https://search.d3.nhle.com/api/v1/search/player",
        params={"culture": "en-us", "limit": 5000, "q": "*", "active": "true"},
        timeout=15,
    )
    dir_df = pd.DataFrame(p_resp.json() if p_resp.ok else [])
    if not dir_df.empty:
        dir_df["norm_name"] = dir_df["name"].apply(normalize_name)

    s_resp = requests.get(f"https://api-web.nhle.com/v1/schedule/{date_str}", timeout=15).json()
    matchups = {}
    for week in s_resp.get("gameWeek", []):
        if week.get("date") == date_str:
            for g in week.get("games", []):
                h = g["homeTeam"]["abbrev"]
                a = g["awayTeam"]["abbrev"]
                matchups[h] = {"opponent": a, "is_home": True}
                matchups[a] = {"opponent": h, "is_home": False}

    stand_r = requests.get("https://api-web.nhle.com/v1/standings/now", timeout=15)
    team_gaa = {}
    if stand_r.ok:
        for t in stand_r.json().get("standings", []):
            ab = t.get("teamAbbrev", {}).get("default", "")
            gp = max(t.get("gamesPlayed", 1), 1)
            ga = t.get("goalAgainst", 0)
            if ab:
                team_gaa[ab] = ga / gp

    return dir_df, matchups, team_gaa


def parse_toi(toi_str: str) -> float:
    if not isinstance(toi_str, str) or ":" not in toi_str:
        return 0.0
    m, s = toi_str.split(":")[:2]
    return int(m) + int(s) / 60.0


def fetch_player_profile_and_logs(pid: str, fallback_team: str) -> dict:
    land_r = requests.get(f"https://api-web.nhle.com/v1/player/{pid}/landing", timeout=10)
    landing = land_r.json() if land_r.ok else {}
    team = landing.get("currentTeamAbbrev", fallback_team)
    sweater = landing.get("sweaterNumber", "")
    pos_code = landing.get("position", "F")
    pos_group = "D" if pos_code == "D" else "F"
    headshot = landing.get("headshot") or f"https://assets.nhle.com/mugs/nhl/{NHL_SEASON}/{team}/{pid}.png"

    first_n = landing.get("firstName", {}).get("default", "")
    last_n = landing.get("lastName", {}).get("default", "")
    official_name = f"{first_n} {last_n}".strip()

    log_r = requests.get(f"https://api-web.nhle.com/v1/player/{pid}/game-log/{NHL_SEASON}/2", timeout=10)
    logs = log_r.json().get("gameLog", []) if log_r.ok else []

    # Do NOT drop Tier 3 call-ups/depth players who have 0 games logged yet this season
    if not logs:
        return {
            "official_name": official_name,
            "team": team,
            "sweater": sweater,
            "pos_group": pos_group,
            "headshot": headshot,
            "team_logo": f"https://assets.nhle.com/logos/nhl/svg/{team}_light.svg",
            "gp": 0,
            "season_gpg": 0.08 if pos_group == "F" else 0.03,
            "season_sog_pg": 1.2,
            "season_sh_pct": 7.5 if pos_group == "F" else 4.0,
            "season_toi": 11.5,
            "season_ppg": 0,
            "l5_goals": 0,
            "l5_gpg": 0.05,
            "l5_sog_pg": 1.2,
            "l5_toi": 11.5,
            "l5_sh_pct": 0.0,
            "l10_gpg": 0.05,
            "l10_sog_pg": 1.2,
            "toi_delta": 0.0,
            "goal_streak": 0,
        }

    gp = len(logs)
    l5, l10 = logs[:5], logs[:10]

    season_g = sum(g.get("goals", 0) for g in logs)
    season_sog = sum(g.get("shots", 0) for g in logs)
    season_ppg = sum(g.get("powerPlayGoals", 0) for g in logs)
    season_toi = sum(parse_toi(g.get("toi", "0:00")) for g in logs) / gp
    season_sh_pct = (season_g / max(season_sog, 1)) * 100.0

    l5_g = sum(g.get("goals", 0) for g in l5)
    l5_sog = sum(g.get("shots", 0) for g in l5)
    l5_toi = sum(parse_toi(g.get("toi", "0:00")) for g in l5) / len(l5)
    l5_sh_pct = (l5_g / max(l5_sog, 1)) * 100.0

    l10_g = sum(g.get("goals", 0) for g in l10)
    l10_sog = sum(g.get("shots", 0) for g in l10)

    streak = 0
    for g in logs:
        if g.get("goals", 0) >= 1:
            streak += 1
        else:
            break

    return {
        "official_name": official_name,
        "team": team,
        "sweater": sweater,
        "pos_group": pos_group,
        "headshot": headshot,
        "team_logo": f"https://assets.nhle.com/logos/nhl/svg/{team}_light.svg",
        "gp": gp,
        "season_gpg": season_g / gp,
        "season_sog_pg": season_sog / gp,
        "season_sh_pct": round(season_sh_pct, 1),
        "season_toi": round(season_toi, 1),
        "season_ppg": season_ppg,
        "l5_goals": l5_g,
        "l5_gpg": l5_g / len(l5),
        "l5_sog_pg": l5_sog / len(l5),
        "l5_toi": round(l5_toi, 1),
        "l5_sh_pct": round(l5_sh_pct, 1),
        "l10_gpg": l10_g / len(l10),
        "l10_sog_pg": l10_sog / len(l10),
        "toi_delta": round(l5_toi - season_toi, 2),
        "goal_streak": streak,
    }


# ==============================================================================
# 7. MULTI-FACTOR ADVANCED SCORING ENGINE (LOCKED — NO FORMULA CHANGES)
# ==============================================================================
def analyze_slate() -> tuple[pd.DataFrame, str, str]:
    today_str = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")
    print(f"🏒 Analyzing Tims NHL Hockey Challenge Slate for {today_str}...")

    nhl_dir, matchups, nhl_team_gaa = fetch_nhl_directory_schedule_and_gaa(today_str)
    mp_skaters, mp_teams, mp_goalies = fetch_moneypuck_data()
    tiers_df = scrape_tims_tiers(matchups, mp_skaters, nhl_dir)
    odds_df = fetch_odds_api_props(ODDS_API_KEY)

    slate_source = tiers_df["Source"].iloc[0] if not tiers_df.empty and "Source" in tiers_df.columns else "HELPER_LIVE"

    df_starters = scrape_confirmed_goalies(mp_goalies["norm_name"].tolist())
    team_goalie_map = {}
    for tm_code, grp in mp_goalies.sort_values("icetime_sec", ascending=False).groupby("team"):
        chosen = grp.iloc[0]
        for _, g_row in grp.iterrows():
            if g_row["norm_name"] in df_starters:
                chosen = g_row
                break
        team_goalie_map[tm_code] = chosen.to_dict()

    avg_ev_xga = mp_teams["ev_xGA_per_60"].mean()
    avg_pk_xga = mp_teams["pk_xGA_per_60"].mean()
    avg_team_gaa = (sum(nhl_team_gaa.values()) / len(nhl_team_gaa)) if nhl_team_gaa else 3.05
    team_def_map = mp_teams.set_index("team").to_dict(orient="index")

    playing_dir = nhl_dir[nhl_dir["teamAbbrev"].isin(set(matchups.keys()))] if not nhl_dir.empty else nhl_dir
    playing_names = playing_dir["norm_name"].tolist() if not playing_dir.empty else []

    def score_candidate_row(row: pd.Series) -> dict | None:
        norm = row["norm_name"]
        matched_norm = norm

        # Step A: Exact / Initial+Last-Name / Fuzzy match against tonight's active rosters
        if playing_names and norm not in playing_names:
            parts = norm.split()
            init_hits = []
            if len(parts) >= 2 and len(parts[0]) == 1:
                init_c, last_c = parts[0], parts[-1]
                init_hits = [pn for pn in playing_names if pn.startswith(init_c) and pn.endswith(last_c)]
            if len(init_hits) == 1:
                matched_norm = init_hits[0]
            else:
                best = process.extractOne(norm, playing_names, scorer=fuzz.WRatio)
                if best and best[1] >= 70:
                    matched_norm = best[0]

        p_match = playing_dir[playing_dir["norm_name"] == matched_norm]
        if p_match.empty and not nhl_dir.empty:
            p_match = nhl_dir[nhl_dir["norm_name"] == matched_norm]
        if p_match.empty:
            return None

        pid = str(p_match.iloc[0]["playerId"])
        fallback_team = p_match.iloc[0].get("teamAbbrev", "")
        prof = fetch_player_profile_and_logs(pid, fallback_team)
        if not prof:
            return None

        team = prof["team"]
        if team not in matchups:
            return None
        opp = matchups[team]["opponent"]
        is_home = matchups[team]["is_home"]

        mp_row = mp_skaters[mp_skaters["norm_name"] == matched_norm]
        if not mp_row.empty:
            mpr = mp_row.iloc[0]
            ixg_pg = float(mpr["ixG_per_game"])
            hd_shots_pg = float(mpr["hd_shots_pg"])
            exp_sh_pct = float(mpr["expected_sh_pct"])
            pp_toi_pg = float(mpr["pp_toi_min_pg"])
            pp_ixg_pg = float(mpr["pp_ixg_pg"])
        else:
            ixg_pg = prof["season_gpg"]
            hd_shots_pg = prof["season_sog_pg"] * 0.25
            exp_sh_pct = 11.0 if prof["pos_group"] == "F" else 5.5
            pp_toi_pg = 0.0
            pp_ixg_pg = 0.0

        # 1. Shot Volume + Empirical-Bayes SH% Regression + ixG Baseline (UNTOUCHED)
        pos_prior_sh = 11.2 if prof["pos_group"] == "F" else 5.5
        regressed_sh_pct = (0.45 * prof["season_sh_pct"]) + (0.40 * exp_sh_pct) + (0.15 * pos_prior_sh)
        volume_implied_gpg = prof["season_sog_pg"] * (regressed_sh_pct / 100.0)

        hd_bonus = min(1.08, 1.0 + max(0.0, (hd_shots_pg - 0.8) * 0.05))
        talent_lambda = ((0.30 * prof["season_gpg"]) + (0.45 * ixg_pg) + (0.25 * volume_implied_gpg)) * hd_bonus

        # 2. Recent Form ("Hot" L5/L10 SOG, Goals, TOI Spike, PP Usage) (UNTOUCHED)
        l5_shot_gpg = prof["l5_sog_pg"] * (regressed_sh_pct / 100.0)
        hot_lambda = (0.35 * prof["l5_gpg"]) + (0.40 * l5_shot_gpg) + (0.25 * prof["l10_gpg"])

        toi_ratio = min(1.10, max(0.92, 1.0 + (prof["toi_delta"] / max(prof["season_toi"], 10.0)) * 0.65))
        pp_boost = 1.04 if (pp_toi_pg >= 2.75 or pp_ixg_pg >= 0.12) else 1.00

        raw_lambda = ((0.58 * talent_lambda) + (0.42 * hot_lambda)) * toi_ratio * pp_boost

        # 3. Opponent Defense (Actual Opp GAA + 5v5 xGA/60 + 4v5 PK xGA/60) (UNTOUCHED)
        pp_unit = str(row.get("PP Line", "")) if pd.notna(row.get("PP Line", "")) else ""
        ev_line = str(row.get("EV Line", "")) if pd.notna(row.get("EV Line", "")) else ""
        is_pp1 = ("PP1" in pp_unit) or (pp_toi_pg >= 2.6)

        opp_def = team_def_map.get(opp, {"ev_xGA_per_60": avg_ev_xga, "pk_xGA_per_60": avg_pk_xga})
        opp_actual_gaa = nhl_team_gaa.get(opp, opp_def.get("mp_team_gaa", avg_team_gaa))

        gaa_mult = opp_actual_gaa / avg_team_gaa
        ev_xga_mult = opp_def["ev_xGA_per_60"] / avg_ev_xga
        pk_xga_mult = opp_def["pk_xGA_per_60"] / avg_pk_xga

        if is_pp1:
            def_mult = (0.35 * gaa_mult) + (0.40 * ev_xga_mult) + (0.25 * pk_xga_mult)
        else:
            def_mult = (0.35 * gaa_mult) + (0.55 * ev_xga_mult) + (0.10 * pk_xga_mult)

        # 4. Starting Goalie Strength (GSAx/60 + Goalie GAA + SV%) (UNTOUCHED)
        opp_g = team_goalie_map.get(
            opp,
            {"name": f"{opp} Starter", "gsax_per_60": 0.0, "goalie_gaa": 2.90, "goalie_sv_pct": 0.903},
        )
        gsax_60 = float(opp_g.get("gsax_per_60", 0.0))
        g_gaa = float(opp_g.get("goalie_gaa", 2.90))
        g_sv = float(opp_g.get("goalie_sv_pct", 0.903))

        gsax_mult = 1.0 - (gsax_60 * 0.24)
        sv_allow_mult = (1.0 - g_sv) / (1.0 - 0.903)
        goalie_mult = max(0.72, min(1.32, (0.65 * gsax_mult) + (0.35 * sv_allow_mult)))

        matchup_factor = def_mult * goalie_mult
        home_mult = 1.03 if is_home else 0.97

        adj_lambda = raw_lambda * matchup_factor * home_mult
        stat_prob = 1.0 - math.exp(-adj_lambda)

        # 5. Sportsbook Anytime Goalscorer Consensus (UNTOUCHED)
        market_prob, best_odds = None, None
        if not odds_df.empty:
            o_row = odds_df[odds_df["norm_name"] == matched_norm]
            if o_row.empty:
                b_o = process.extractOne(matched_norm, odds_df["norm_name"].tolist(), scorer=fuzz.WRatio)
                if b_o and b_o[1] >= 85:
                    o_row = odds_df[odds_df["norm_name"] == b_o[0]]
            if not o_row.empty:
                market_prob = float(o_row.iloc[0]["market_goal_prob"])
                best_odds = int(o_row.iloc[0]["best_american_odds"])

        final_prob = (0.55 * market_prob + 0.45 * stat_prob) if market_prob is not None else stat_prob

        # 6. Emoji Status Badges (UNTOUCHED)
        is_hot = (prof["goal_streak"] >= 2) or (prof["l5_goals"] >= 3) or (prof["l5_sog_pg"] >= 4.0)
        is_tough = (matchup_factor <= 0.90) or (gsax_60 >= 0.40) or (opp_actual_gaa <= 2.55 and g_sv >= 0.912)
        is_soft = (matchup_factor >= 1.12) or (opp_actual_gaa >= 3.45)

        emojis, badges = [], []
        if is_hot:
            emojis.append("🔥")
            streak_txt = f"{prof['goal_streak']}G streak" if prof["goal_streak"] >= 2 else f"{prof['l5_goals']}G in L5"
            badges.append(f"🔥 Hot Form: {streak_txt} • {prof['l5_sog_pg']:.1f} SOG/g • {prof['l5_toi']}m TOI")
        if is_tough:
            emojis.append("❗")
            badges.append(
                f"❗ Tough Matchup: {opp} ({opp_actual_gaa:.2f} GAA) • {opp_g['name']} (.{int(round(g_sv*1000)):03d} SV%, {gsax_60:+.2f} GSAx/60)"
            )
        elif is_soft:
            emojis.append("🎯")
            badges.append(
                f"🎯 Soft Defense: {opp} ({opp_actual_gaa:.2f} GAA) • {opp_g['name']} ({g_gaa:.2f} GAA, {matchup_factor:.2f}x boost)"
            )
        if (exp_sh_pct - prof["season_sh_pct"] >= 3.5) or (ixg_pg - prof["season_gpg"] >= 0.11):
            emojis.append("📈")
            badges.append(
                f"📈 Due to Score: {prof['season_sh_pct']}% SH% vs {exp_sh_pct:.1f}% xSH% ({ixg_pg:.2f} ixG/g)"
            )

        deploy_parts = [x for x in [ev_line, pp_unit] if x and x != "nan"]
        if not pp_unit and pp_toi_pg >= 2.5:
            deploy_parts.append(f"PP1 ({pp_toi_pg:.1f}m)")

        return {
            "Tier": int(row["Tier"]),
            "Player": prof["official_name"] or row["Full_Name"],
            "norm_name": matched_norm,
            "Team": team,
            "Sweater": f"#{prof['sweater']}" if prof["sweater"] else "",
            "Pos": prof["pos_group"],
            "HeadshotURL": prof["headshot"],
            "TeamLogoURL": prof["team_logo"],
            "Matchup": f"{'vs' if is_home else '@'} {opp}",
            "Deployment": " • ".join(deploy_parts) if deploy_parts else "EV",
            "Emojis": " ".join(emojis),
            "Badges": badges,
            "SeasonGPG": round(prof["season_gpg"], 2),
            "ixGPG": round(ixg_pg, 2),
            "SeasonSOG": round(prof["season_sog_pg"], 1),
            "SH_Pct": prof["season_sh_pct"],
            "xSH_Pct": round(exp_sh_pct, 1),
            "TOI": prof["season_toi"],
            "TOI_Delta": prof["toi_delta"],
            "PP_TOI": round(pp_toi_pg, 1),
            "HD_SOG": round(hd_shots_pg, 2),
            "L5_SOG": round(prof["l5_sog_pg"], 1),
            "L5_G": prof["l5_goals"],
            "OppGAA": round(opp_actual_gaa, 2),
            "OppGoalieName": opp_g["name"],
            "OppGoalieGAA": round(g_gaa, 2),
            "MatchupMult": round(matchup_factor, 2),
            "Odds": f"{best_odds:+d}" if best_odds else "—",
            "FinalProb": round(final_prob * 100, 1),
        }

    records = []
    seen_tier_players = set()
    for _, row in tiers_df.iterrows():
        rec = score_candidate_row(row)
        if rec and (rec["Tier"], rec["norm_name"]) not in seen_tier_players:
            seen_tier_players.add((rec["Tier"], rec["norm_name"]))
            records.append(rec)

    # Guarantee every tier (including Tier 3) has at least 3 ranked options (#1, #2, #3)
    already_used_names = {r["norm_name"] for r in records}
    tier_counts = {t: sum(1 for r in records if r["Tier"] == t) for t in [1, 2, 3]}
    if any(cnt < 3 for cnt in tier_counts.values()):
        backup_pool = build_nhl_schedule_fallback_tiers(matchups, mp_skaters)
        for t in [1, 2, 3]:
            if tier_counts[t] < 3:
                t_cands = backup_pool[backup_pool["Tier"] == t]
                if len(t_cands) < 3:
                    t_cands = backup_pool
                for _, b_row in t_cands.iterrows():
                    if tier_counts[t] >= 3:
                        break
                    if b_row["norm_name"] in already_used_names:
                        continue
                    b_copy = b_row.copy()
                    b_copy["Tier"] = t
                    rec = score_candidate_row(b_copy)
                    if rec and rec["norm_name"] not in already_used_names:
                        already_used_names.add(rec["norm_name"])
                        records.append(rec)
                        tier_counts[t] += 1

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.sort_values(["Tier", "FinalProb"], ascending=[True, False]).reset_index(drop=True)
    return df, today_str, slate_source


# ==============================================================================
# 8. BUILD ZERO-JS CLICKABLE MOBILE HTML (PURE CSS TABS + <DETAILS> DRAWERS)
# ==============================================================================
def render_tims_mobile_html(df: pd.DataFrame, date_str: str, slate_source: str) -> str:
    print("🖼️ Embedding NHL player headshots & team logos directly into HTML for offline iPhone viewing...")
    top3_per_tier = {}
    for t in [1, 2, 3]:
        tier_rows = df[df["Tier"] == t].head(3).to_dict(orient="records") if not df.empty else []
        for p in tier_rows:
            p["HeadshotData"] = fetch_image_as_data_uri(p["HeadshotURL"], player_initials_svg(p["Player"]))
            p["TeamLogoData"] = fetch_image_as_data_uri(p["TeamLogoURL"], team_abbrev_svg(p["Team"]))
        top3_per_tier[t] = tier_rows

    top1_per_tier = [top3_per_tier[t][0] for t in [1, 2, 3] if top3_per_tier[t]]

    p_none = 1.0
    for p in top1_per_tier:
        p_none *= (1.0 - (p["FinalProb"] / 100.0))
    streak_keep_prob = round((1.0 - p_none) * 100, 1) if top1_per_tier else 0.0

    source_note = (
        ""
        if slate_source == "HELPER_LIVE"
        else '<div class="fallback-notice">⚠️ Helper tables were refreshing — showing projected Tiers 1/2/3 from tonight\'s active NHL rosters.</div>'
    )

    def build_card(p: dict, rank: int, is_summary: bool = False) -> str:
        name_esc = html.escape(str(p["Player"]))
        sub_parts = [p["Team"]]
        if p["Sweater"]:
            sub_parts.append(p["Sweater"])
        sub_parts.append(p["Pos"])
        meta_line = " - ".join(sub_parts)

        toi_sign = f"({p['TOI_Delta']:+.1f}m L5)" if abs(p["TOI_Delta"]) >= 0.4 else ""
        badges_html = "".join(f'<div class="reason-banner">{html.escape(b)}</div>' for b in p["Badges"])
        emojis_span = f'<span class="emoji-cluster">{p["Emojis"]}</span>' if p["Emojis"] else ""

        rank_cls = "rank-1" if rank == 1 else "rank-alt"
        tier_tag = (
            f'<span class="tier-chip">PICK #{p["Tier"]}</span>'
            if is_summary
            else f'<span class="rank-chip {rank_cls}">#{rank}</span>'
        )

        lock_svg = """
        <svg class="lock-icon" viewBox="0 0 24 24" width="18" height="18" fill="#3D2322" aria-hidden="true">
          <path d="M17 9h-1V7a4 4 0 0 0-8 0v2H7a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2zm-6 7.73V18a1 1 0 0 0 2 0v-1.27a2 2 0 1 0-2 0zM10 9V7a2 2 0 0 1 4 0v2h-4z"/>
        </svg>""" if rank == 1 else ""

        fourth_metric_lbl = "BOOK ODDS" if p["Odds"] != "—" else "USAGE / PP"
        fourth_metric_val = p["Odds"] if p["Odds"] != "—" else f"{html.escape(p['Deployment'])} ({p['PP_TOI']}m)"

        # Native HTML5 <details>/<summary>: #1 picks start open, #2 & #3 tap open WITHOUT JavaScript!
        open_attr = " open" if rank == 1 else ""

        return f"""
        <details class="player-card {'card-top' if rank == 1 else ''}"{open_attr}>
          <summary class="card-main">
            <div class="avatar-wrap">
              <img class="headshot" src="{p['HeadshotData']}" alt="{name_esc}">
              <div class="team-badge">
                <img src="{p['TeamLogoData']}" alt="{p['Team']}">
              </div>
            </div>

            <div class="player-info">
              <div class="top-label-row">
                {tier_tag}
                <span class="matchup-label">{html.escape(p['Matchup'])} • {p['OppGAA']} GAA</span>
              </div>
              <div class="name-row">
                <span class="player-name">{name_esc}</span>
                {emojis_span}
              </div>
              <div class="player-sub">{html.escape(meta_line)}</div>
            </div>

            <div class="right-score">
              <div class="prob-box {'prob-high' if rank == 1 else ''}">
                <span class="prob-num">{p['FinalProb']}%</span>
                <span class="prob-lbl">GOAL</span>
              </div>
              {lock_svg}
            </div>
          </summary>

          <div class="card-details">
            {badges_html}
            <div class="stats-grid">
              <div class="stat-cell">
                <span class="st-lbl">EXPECTED GOALS</span>
                <span class="st-val">{p['ixGPG']} ixG/G <small>({p['SeasonGPG']} G/G)</small></span>
              </div>
              <div class="stat-cell">
                <span class="st-lbl">SHOT VOLUME</span>
                <span class="st-val">{p['SeasonSOG']} SOG/G <small>(L5: {p['L5_SOG']})</small></span>
              </div>
              <div class="stat-cell">
                <span class="st-lbl">SHOOTING %</span>
                <span class="st-val">{p['SH_Pct']}% <small>(xSH {p['xSH_Pct']}%)</small></span>
              </div>
              <div class="stat-cell">
                <span class="st-lbl">ICE TIME (TOI)</span>
                <span class="st-val">{p['TOI']}m <small>{toi_sign}</small></span>
              </div>
              <div class="stat-cell">
                <span class="st-lbl">OPP GOALIE</span>
                <span class="st-val">{html.escape(p['OppGoalieName'])} <small>({p['OppGoalieGAA']} GAA)</small></span>
              </div>
              <div class="stat-cell">
                <span class="st-lbl">{fourth_metric_lbl}</span>
                <span class="st-val">{fourth_metric_val}</span>
              </div>
            </div>
          </div>
        </details>
        """

    summary_cards = "".join(build_card(p, rank=1, is_summary=True) for p in top1_per_tier)
    tier_sections_all, tier_tabs_individual = "", ""

    for t in [1, 2, 3]:
        cards_html = "".join(build_card(p, idx + 1) for idx, p in enumerate(top3_per_tier[t]))
        if not cards_html:
            cards_html = '<div class="empty-msg">No eligible players found for this tier right now.</div>'
        tier_sections_all += f'<h2 class="tier-header">TIER {t} — TOP 3 OPTIONS</h2>{cards_html}'
        tier_tabs_individual += f'<section id="pane-tier{t}" class="tab-pane"><h2 class="tier-header">PICK #{t} — TOP 3 RANKED PLAYERS</h2>{cards_html}</section>'

    short_date = date_str[5:] if len(date_str) == 10 else date_str

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<meta name="theme-color" content="#121212">
<title>Tims Hockey Challenge — {date_str}</title>
<style>
  :root {{
    --tims-black: #121212;
    --tims-red: #C8102E;
    --tims-navy: #0D2240;
    --bg-page: #E5E7EB;
    --bg-app: #FFFFFF;
    --card-bg: #F3F4F6;
    --card-top-bg: #F8F9FA;
    --text-dark: #111827;
    --text-muted: #6B7280;
  }}
  * {{
    box-sizing: border-box;
    margin: 0;
    padding: 0;
    -webkit-tap-highlight-color: transparent;
    -webkit-text-size-adjust: 100%;
  }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: var(--bg-page);
    color: var(--text-dark);
    display: flex;
    justify-content: center;
    min-height: 100vh;
  }}
  .app-shell {{
    width: 100%;
    max-width: 460px;
    background: var(--bg-app);
    min-height: 100vh;
    box-shadow: 0 10px 35px rgba(0, 0, 0, 0.16);
    display: flex;
    flex-direction: column;
    padding-bottom: 24px;
  }}
  @media (max-width: 540px) {{
    body {{ background: var(--bg-app); }}
    .app-shell {{ max-width: 100%; box-shadow: none; }}
  }}
  /* PURE-CSS RADIO INPUTS (HIDDEN) — WORKS IN WHATSAPP & FILES QUICKLOOK WITHOUT JS! */
  .tab-radio {{
    position: absolute;
    opacity: 0;
    pointer-events: none;
  }}
  /* COMPACT, PERFECTLY CENTERED TIMS HEADER */
  .app-header {{
    background: var(--tims-black);
    color: #FFFFFF;
    padding: 10px 14px 0 14px;
    position: sticky;
    top: 0;
    z-index: 100;
    box-shadow: 0 2px 10px rgba(0,0,0,0.22);
  }}
  .header-top {{
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    align-items: center;
    margin-bottom: 6px;
  }}
  .header-left {{ display: flex; justify-content: flex-start; align-items: center; }}
  .header-center {{ display: flex; justify-content: center; align-items: center; }}
  .header-right {{ display: flex; justify-content: flex-end; align-items: center; }}
  .date-pill {{
    font-size: 11px;
    font-weight: 700;
    color: #D1D5DB;
    background: #242424;
    padding: 5px 9px;
    border-radius: 999px;
    white-space: nowrap;
  }}
  .logo-svg {{ display: block; width: 172px; height: 58px; }}
  .streak-ring {{
    width: 48px;
    height: 48px;
    border-radius: 50%;
    border: 2.5px solid #F59E0B;
    background: #222222;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 2px;
    flex-shrink: 0;
  }}
  .streak-top {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 1px;
    font-size: 10.5px;
    font-weight: 800;
    color: #FFFFFF;
    line-height: 1;
  }}
  .streak-flame {{ font-size: 10px; line-height: 1; }}
  .streak-lbl {{
    display: block;
    font-size: 7px;
    color: #FCD34D;
    font-weight: 800;
    letter-spacing: 0.3px;
    line-height: 1;
    margin-top: 3px;
  }}
  /* PURE-CSS NAV TAB LABELS */
  .nav-tabs {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 2px;
  }}
  .nav-lbl {{
    color: #9CA3AF;
    font-size: 13.5px;
    font-weight: 700;
    padding: 9px 4px 11px 4px;
    cursor: pointer;
    position: relative;
    text-align: center;
    min-height: 40px;
    display: flex;
    align-items: center;
    justify-content: center;
    user-select: none;
  }}
  /* ACTIVE TAB HIGHLIGHTING VIA PURE CSS :checked */
  #rad-play:checked ~ .app-header label[for="rad-play"],
  #rad-tier1:checked ~ .app-header label[for="rad-tier1"],
  #rad-tier2:checked ~ .app-header label[for="rad-tier2"],
  #rad-tier3:checked ~ .app-header label[for="rad-tier3"] {{
    color: #FFFFFF;
  }}
  #rad-play:checked ~ .app-header label[for="rad-play"]::after,
  #rad-tier1:checked ~ .app-header label[for="rad-tier1"]::after,
  #rad-tier2:checked ~ .app-header label[for="rad-tier2"]::after,
  #rad-tier3:checked ~ .app-header label[for="rad-tier3"]::after {{
    content: "";
    position: absolute;
    left: 14%;
    right: 14%;
    bottom: 0;
    height: 3px;
    background: #FFFFFF;
    border-radius: 3px 3px 0 0;
  }}
  /* PURE CSS TAB PANE SWITCHING */
  .tab-pane {{ display: none; }}
  #rad-play:checked ~ .content #pane-play,
  #rad-tier1:checked ~ .content #pane-tier1,
  #rad-tier2:checked ~ .content #pane-tier2,
  #rad-tier3:checked ~ .content #pane-tier3 {{
    display: block;
  }}
  /* COMPACT EMOJI LEGEND */
  .legend-bar {{
    background: #F9FAFB;
    border-bottom: 1px solid #E5E7EB;
    padding: 8px 10px;
    display: flex;
    flex-wrap: wrap;
    gap: 6px 12px;
    justify-content: center;
    font-size: 11px;
    color: #4B5563;
    font-weight: 600;
  }}
  .content {{ padding: 12px 12px 20px 12px; flex: 1; }}
  .fallback-notice {{
    background: #FEF3C7;
    color: #92400E;
    font-size: 12px;
    font-weight: 600;
    padding: 9px 12px;
    border-radius: 10px;
    margin-bottom: 12px;
    line-height: 1.35;
  }}
  .streak-banner {{
    background: linear-gradient(135deg, #1E293B 0%, #0F172A 100%);
    color: #FFFFFF;
    border-radius: 14px;
    padding: 13px 15px;
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }}
  .streak-banner-title {{ font-size: 11.5px; color: #E2E8F0; font-weight: 800; letter-spacing: 0.4px; }}
  .streak-banner-sub {{ font-size: 11px; color: #94A3B8; margin-top: 2px; }}
  .streak-banner-val {{ font-size: 22px; font-weight: 900; color: #FBBF24; flex-shrink: 0; }}
  .tier-header {{
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: #6B7280;
    margin: 18px 4px 8px 4px;
    text-transform: uppercase;
  }}
  /* NATIVE <DETAILS>/<SUMMARY> PLAYER CARDS (ZERO-JS EXPAND/COLLAPSE) */
  .player-card {{
    background: var(--card-bg);
    border-radius: 15px;
    padding: 12px;
    margin-bottom: 10px;
    border: 1.5px solid #E5E7EB;
  }}
  .player-card.card-top {{
    background: var(--card-top-bg);
    border-color: rgba(200, 16, 46, 0.35);
    box-shadow: 0 2px 8px rgba(200, 16, 46, 0.06);
  }}
  summary.card-main {{
    list-style: none;
    display: flex;
    align-items: center;
    gap: 11px;
    cursor: pointer;
  }}
  summary.card-main::-webkit-details-marker {{ display: none; }}
  summary.card-main::marker {{ content: ""; }}
  .avatar-wrap {{ position: relative; width: 58px; height: 58px; flex-shrink: 0; }}
  .headshot {{
    width: 58px;
    height: 58px;
    border-radius: 50%;
    object-fit: cover;
    background: #D1D5DB;
    border: 2px solid #FFFFFF;
    box-shadow: 0 1px 3px rgba(0,0,0,0.12);
    display: block;
  }}
  .team-badge {{
    position: absolute;
    bottom: -2px;
    right: -3px;
    width: 24px;
    height: 24px;
    border-radius: 50%;
    background: #FFFFFF;
    box-shadow: 0 1px 4px rgba(0,0,0,0.22);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2px;
  }}
  .team-badge img {{ width: 19px; height: 19px; object-fit: contain; display: block; }}
  .player-info {{ flex: 1; min-width: 0; }}
  .top-label-row {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 5px;
    margin-bottom: 2px;
  }}
  .tier-chip, .rank-chip {{
    font-size: 10px;
    font-weight: 800;
    padding: 2px 6px;
    border-radius: 5px;
    letter-spacing: 0.3px;
  }}
  .tier-chip, .rank-1 {{ background: var(--tims-red); color: #FFFFFF; }}
  .rank-alt {{ background: #D1D5DB; color: #1F2937; }}
  .matchup-label {{ font-size: 11px; font-weight: 700; color: #4B5563; }}
  .name-row {{ display: flex; align-items: center; gap: 4px; min-width: 0; }}
  .player-name {{
    font-size: 16.5px;
    font-weight: 800;
    color: var(--text-dark);
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .emoji-cluster {{ font-size: 14.5px; flex-shrink: 0; line-height: 1; }}
  .player-sub {{ font-size: 12.5px; font-weight: 700; color: var(--text-muted); margin-top: 1px; }}
  .right-score {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
  .prob-box {{
    background: #FFFFFF;
    border: 1.5px solid #D1D5DB;
    border-radius: 11px;
    padding: 6px 8px;
    text-align: center;
    min-width: 54px;
  }}
  .prob-box.prob-high {{ border-color: var(--tims-red); background: #FFF5F6; }}
  .prob-num {{ display: block; font-size: 14.5px; font-weight: 900; color: #111827; line-height: 1.1; }}
  .prob-lbl {{ display: block; font-size: 8.5px; font-weight: 800; color: #6B7280; margin-top: 1px; letter-spacing: 0.4px; }}
  .lock-icon {{ flex-shrink: 0; opacity: 0.88; }}
  .card-details {{
    margin-top: 11px;
    padding-top: 10px;
    border-top: 1px solid #E5E7EB;
  }}
  .reason-banner {{
    font-size: 11.5px;
    font-weight: 600;
    color: #1F2937;
    background: #FFFFFF;
    border-left: 3px solid var(--tims-red);
    padding: 6px 9px;
    border-radius: 6px;
    margin-bottom: 6px;
    line-height: 1.35;
  }}
  .stats-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px;
    margin-top: 7px;
  }}
  .stat-cell {{
    background: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 8px;
    padding: 6px 8px;
    min-width: 0;
  }}
  .st-lbl {{
    display: block;
    font-size: 9px;
    font-weight: 800;
    color: #6B7280;
    letter-spacing: 0.4px;
    margin-bottom: 2px;
  }}
  .st-val {{
    display: block;
    font-size: 12px;
    font-weight: 800;
    color: #111827;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .st-val small {{ font-weight: 600; color: #6B7280; font-size: 10.5px; }}
  .tap-hint {{
    text-align: center;
    font-size: 11.5px;
    color: #6B7280;
    margin: 6px 0 14px;
    font-weight: 500;
  }}
  .empty-msg {{
    text-align: center;
    padding: 22px 12px;
    color: #6B7280;
    font-size: 13px;
  }}
</style>
</head>
<body>
<div class="app-shell">
  <!-- PURE-CSS TAB STATE CONTROLLERS (NO JAVASCRIPT NEEDED) -->
  <input type="radio" name="tims-nav" id="rad-play" class="tab-radio" checked>
  <input type="radio" name="tims-nav" id="rad-tier1" class="tab-radio">
  <input type="radio" name="tims-nav" id="rad-tier2" class="tab-radio">
  <input type="radio" name="tims-nav" id="rad-tier3" class="tab-radio">

  <header class="app-header">
    <div class="header-top">
      <div class="header-left">
        <div class="date-pill">{short_date}</div>
      </div>

      <div class="header-center">
        <svg class="logo-svg" width="172" height="58" viewBox="0 0 260 92" xmlns="http://www.w3.org/2000/svg">
          <text x="116" y="19" fill="#FFFFFF" font-family="Georgia, serif" font-weight="bold" font-style="italic" font-size="20" text-anchor="end">Tims</text>
          <polygon points="125,5 141,5 144,17 133,24 122,17" fill="#222" stroke="#D1D5DB" stroke-width="1.5"/>
          <text x="133" y="16" fill="#FFFFFF" font-family="Arial, sans-serif" font-weight="bold" font-size="7" text-anchor="middle">NHL</text>
          <polygon points="18,45 45,45 45,72 18,72 25,58.5" fill="#C8102E" stroke="#FFFFFF" stroke-width="2.5"/>
          <polygon points="242,45 215,45 215,72 242,72 235,58.5" fill="#C8102E" stroke="#FFFFFF" stroke-width="2.5"/>
          <rect x="36" y="28" width="188" height="36" rx="2" fill="#0D2240" stroke="#FFFFFF" stroke-width="3"/>
          <text x="130" y="54" fill="#FFFFFF" font-family="Arial Black, Impact, sans-serif" font-weight="900" font-size="25" letter-spacing="2.5" text-anchor="middle">HOCKEY</text>
          <rect x="52" y="63" width="156" height="22" rx="1" fill="#C8102E" stroke="#FFFFFF" stroke-width="2.5"/>
          <text x="130" y="78" fill="#FFFFFF" font-family="Arial, sans-serif" font-weight="800" font-size="11.5" letter-spacing="3.5" text-anchor="middle">CHALLENGE</text>
        </svg>
      </div>

      <div class="header-right">
        <div class="streak-ring">
          <div class="streak-top"><span class="streak-flame">🔥</span><span>{round(streak_keep_prob)}%</span></div>
          <span class="streak-lbl">STREAK</span>
        </div>
      </div>
    </div>

    <nav class="nav-tabs">
      <label class="nav-lbl" for="rad-play">Play Now</label>
      <label class="nav-lbl" for="rad-tier1">Tier 1</label>
      <label class="nav-lbl" for="rad-tier2">Tier 2</label>
      <label class="nav-lbl" for="rad-tier3">Tier 3</label>
    </nav>
  </header>

  <div class="legend-bar">
    <span>🔥 Hot</span>
    <span>❗ Tough Opp</span>
    <span>🎯 Soft Def</span>
    <span>📈 Due (xG/SH%)</span>
  </div>

  <main class="content">
    <section id="pane-play" class="tab-pane">
      {source_note}
      <div class="streak-banner">
        <div>
          <div class="streak-banner-title">OPTIMAL 3-PICK LOCKED LINEUP</div>
          <div class="streak-banner-sub">Combined chance at least 1 pick scores</div>
        </div>
        <div class="streak-banner-val">{streak_keep_prob}%</div>
      </div>
      {summary_cards}
      <div class="tap-hint">Tap any card to expand or collapse stats</div>
      {tier_sections_all}
    </section>
    {tier_tabs_individual}
  </main>
</div>
</body>
</html>"""


# ==============================================================================
# 9. RUN PIPELINE, SAVE MOBILE HTML, PREVIEW & AUTO-DOWNLOAD
# ==============================================================================
rankings_df, slate_date, slate_src = analyze_slate()
html_output = render_tims_mobile_html(rankings_df, slate_date, slate_src)

os.makedirs("public", exist_ok=True)
output_filename = "public/index.html"
with open(output_filename, "w", encoding="utf-8") as f:
    f.write(html_output)

print(f"✅ Generated mobile web app: {output_filename}")
