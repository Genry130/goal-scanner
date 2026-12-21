import os
import json
import datetime
import requests
from concurrent.futures import ThreadPoolExecutor

TG_TOKEN = os.environ.get("TG_TOKEN", "")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "")

# Фильтры "Стук в дверь" (ТБ 0.5 в матче при 0:0 на 15-35')
MIN_MINUTE = 15
MAX_MINUTE = 35
MIN_SHOTS_ON_TARGET = 3        # Выстрелы в цель >= 3
MIN_TOTAL_SHOTS = 6            # Минимум 6 ударов всего
MIN_ACTIVITY_INDEX = 0.45      # Аналог Импульса >= 60

STATE_FILE = "sent_matches.json"

ESPN_HOST = "".join(["site.api.", "espn", ".com"])
SOFA_API = "".join(["https://api.", "sofascore", ".com/api/v1"])
TG_HOST = "".join(["api.", "telegram", ".org"])

SOFA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://sofascore.com",
    "Origin": "https://sofascore.com",
}

LEAGUES = [
    "all",
    "eng.1", "eng.2", "eng.3", "eng.4",
    "esp.1", "esp.2", "esp.3",
    "ita.1", "ita.2", "ita.3",
    "ger.1", "ger.2", "ger.3",
    "fra.1", "fra.2", "fra.3",
    "eng.fa", "eng.league_cup",
    "esp.copa_del_rey", "ita.coppa_italia",
    "ger.dfb_pokal", "fra.coupe_de_france",
    "ned.cup", "por.taca.portugal", "sco.tennents",
    "uefa.champions", "uefa.europa", "uefa.europa.conf", "uefa.nations",
    "ned.1", "ned.2", "bel.1", "bel.2", "por.1", "por.2",
    "tur.1", "tur.2", "sco.1", "sco.2",
    "gre.1", "aut.1", "sui.1", "den.1", "swe.1", "nor.1", "fin.1",
    "pol.1", "cze.1", "cro.1", "rou.1", "hun.1", "srb.1", "bul.1", "svk.1", "svn.1",
    "isr.1", "cyp.1",
    "sau.1", "uae.1", "qat.1",
    "jpn.1", "jpn.2", "kor.1", "chn.1", "ind.1", "aus.1",
    "rsa.1", "egy.1",
    "usa.1", "usa.usl.1", "mex.1", "mex.2",
    "bra.1", "bra.2", "arg.1", "arg.2",
    "col.1", "chi.1", "per.1", "uru.1", "ecu.1", "par.1",
    "conmebol.libertadores", "conmebol.sudamericana",
]

def load_state():
    default_state = {"matches": {}, "wins": 0, "losses": 0}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("matches", {})
                data.setdefault("wins", 0)
                data.setdefault("losses", 0)
                return data
        except Exception:
            pass
    return default_state

def save_state(state):
    matches = state.get("matches", {})
    if len(matches) > 500:
        last_keys = list(matches.keys())[-500:]
        state["matches"] = {k: matches[k] for k in last_keys}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def send_telegram(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        return
    try:
        url = f"https://{TG_HOST}/bot{TG_TOKEN}/sendMessage"
        requests.post(
            url,
            json={"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
    except Exception as e:
        print("Ошибка Telegram:", e)

def get_stat_val(competitor, stat_names):
    for s in competitor.get("statistics", []):
        if isinstance(s, dict) and s.get("name") in stat_names:
            try:
                return int(float(s.get("displayValue", 0)))
            except Exception:
                return 0
    return 0

def american_to_decimal(am_odd):
    try:
        val = float(am_odd)
        if val > 0:
            return round(1 + val / 100, 2)
        elif val < 0:
            return round(1 + 100 / abs(val), 2)
    except Exception:
        pass
    return None

def parse_prematch_odds(comp):
    try:
        odds_list = comp.get("odds") or []
        if not odds_list or not isinstance(odds_list[0], dict):
            return ""
        od = odds_list[0]
        total_line = od.get("overUnder")
        ml = od.get("moneyline") or {}
        h_dec = american_to_decimal((ml.get("home") or {}).get("close", {}).get("odds"))
        d_dec = american_to_decimal((ml.get("draw") or {}).get("close", {}).get("odds"))
        a_dec = american_to_decimal((ml.get("away") or {}).get("close", {}).get("odds"))
        parts = []
        if total_line:
            parts.append(f"Тотал линии: <b>{total_line}</b>")
        if h_dec and d_dec and a_dec:
            parts.append(f"Кэфы (П1/Х/П2): <b>{h_dec} / {d_dec} / {a_dec}</b>")
        return "\n📊 " + " | ".join(parts) if parts else ""
    except Exception:
        return ""

def format_stats_line(state):
    wins = state.get("wins", 0)
    losses = state.get("losses", 0)
    total = wins + losses
    if total == 0:
        return "\n📈 Статистика: <b>0✅ / 0❌</b>"
    winrate = round((wins / total) * 100, 1)
    return f"\n📈 Статистика: <b>{wins}✅ / {losses}❌ ({winrate}%)</b>"
def fetch_espn_events():
    events_by_id = {}
    today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")

    def get_league(league):
        try:
            url = f"https://{ESPN_HOST}/apis/site/v2/sports/soccer/{league}/scoreboard?dates={today_str}&limit=500"
            res = requests.get(url, timeout=8)
            if res.status_code == 200:
                return res.json().get("events") or []
        except Exception:
            pass
        return []

    with ThreadPoolExecutor(max_workers=20) as executor:
        for ev_list in executor.map(get_league, LEAGUES):
            for ev in ev_list:
                if isinstance(ev, dict) and ev.get("id"):
                    events_by_id[str(ev.get("id"))] = ev

    return events_by_id

def fetch_sofascore_live():
    try:
        res = requests.get(f"{SOFA_API}/sport/football/events/live", headers=SOFA_HEADERS, timeout=8)
        if res.status_code == 200:
            return res.json().get("events") or []
    except Exception:
        pass
    return []

def get_sofa_stats(event_id):
    try:
        res = requests.get(f"{SOFA_API}/event/{event_id}/statistics", headers=SOFA_HEADERS, timeout=6)
        if res.status_code != 200:
            return 0, 0, 0
        data = res.json().get("statistics") or []
        period_all = next((p for p in data if p.get("period") == "ALL"), None)
        if not period_all:
            return 0, 0, 0

        total_shots, shots_on, corners = 0, 0, 0
        for group in period_all.get("groups") or []:
            for item in group.get("statisticsItems") or []:
                key = item.get("key", "")
                h_val = int(float(item.get("homeValue", 0) or 0))
                a_val = int(float(item.get("awayValue", 0) or 0))
                if key == "totalShotsOnGoal":
                    total_shots = h_val + a_val
                elif key == "shotsOnGoal":
                    shots_on = h_val + a_val
                elif key == "cornerKicks":
                    corners = h_val + a_val
        return total_shots, shots_on, corners
    except Exception:
        return 0, 0, 0

def main():
    state_data = load_state()
    matches_db = state_data["matches"]

    espn_events = fetch_espn_events()
    sofa_events = fetch_sofascore_live()
    sofa_by_id = {f"sofa_{e.get('id')}": e for e in sofa_events if isinstance(e, dict) and e.get("id")}

    updated = False

    # 1. Проверяем завершение матчей (ESPN + SofaScore)
    for mid, info in list(matches_db.items()):
        if not isinstance(info, dict) or info.get("status") != "pending":
            continue

        if mid.startswith("sofa_"):
            sev = sofa_by_id.get(mid)
            if not sev:
                try:
                    raw_id = mid.replace("sofa_", "")
                    r = requests.get(f"{SOFA_API}/event/{raw_id}", headers=SOFA_HEADERS, timeout=6)
                    if r.status_code == 200:
                        sev = r.json().get("event")
                except Exception:
                    pass
            if not sev:
                continue

            h_sc = int((sev.get("homeScore") or {}).get("current", 0) or 0)
            a_sc = int((sev.get("awayScore") or {}).get("current", 0) or 0)
            st_type = ((sev.get("status") or {}).get("type") or "").lower()

            if (h_sc + a_sc) > 0:
                info["status"] = "win"
                state_data["wins"] += 1
                updated = True
            elif st_type == "finished":
                info["status"] = "loss"
                state_data["losses"] += 1
                updated = True
        else:
            ev = espn_events.get(mid)
            if not ev:
                continue
            status = ev.get("status") or {}
            game_state = (status.get("type") or {}).get("state", "")
            comp = (ev.get("competitions") or [{}])[0]
            competitors = comp.get("competitors") or []
            if len(competitors) < 2:
                continue
            home = competitors[0] if competitors[0].get("homeAway") == "home" else competitors[1]
            away = competitors[1] if competitors[0].get("homeAway") == "home" else competitors[0]
            current_goals = int(home.get("score", 0) or 0) + int(away.get("score", 0) or 0)

            if current_goals > 0:
                info["status"] = "win"
                state_data["wins"] += 1
                updated = True
            elif game_state == "post":
                info["status"] = "loss"
                state_data["losses"] += 1
                updated = True

    seen_names = {(v.get("match") or "").lower() for v in matches_db.values() if isinstance(v, dict)}

    # 2. Сканируем ESPN
    for event_id, ev in espn_events.items():
        if event_id in matches_db:
            continue
        status = ev.get("status") or {}
        if (status.get("type") or {}).get("state", "") != "in" or status.get("period", 0) != 1:
            continue
        elapsed = int(status.get("clock", 0) // 60)
        if not (MIN_MINUTE <= elapsed <= MAX_MINUTE):
            continue

        comp = (ev.get("competitions") or [{}])[0]
        competitors = comp.get("competitors") or []
        if len(competitors) < 2:
            continue
        home = competitors[0] if competitors[0].get("homeAway") == "home" else competitors[1]
        away = competitors[1] if competitors[0].get("homeAway") == "home" else competitors[0]

        if int(home.get("score", 0) or 0) != 0 or int(away.get("score", 0) or 0) != 0:
            continue

        shots_on_target = get_stat_val(home, ["shotsOnTarget"]) + get_stat_val(away, ["shotsOnTarget"])
        total_shots = get_stat_val(home, ["totalShots"]) + get_stat_val(away, ["totalShots"])
        corners = get_stat_val(home, ["wonCorners"]) + get_stat_val(away, ["wonCorners"])
        red_cards = get_stat_val(home, ["redCards"]) + get_stat_val(away, ["redCards"])

        if red_cards != 0:
            continue

        activity_index = round((total_shots + shots_on_target + corners * 0.5) / max(elapsed, 1), 2)
        if shots_on_target >= MIN_SHOTS_ON_TARGET and total_shots >= MIN_TOTAL_SHOTS and activity_index >= MIN_ACTIVITY_INDEX:
            league_name = (ev.get("season") or {}).get("slug", "")
            home_name = (home.get("team") or {}).get("displayName", "Home")
            away_name = (away.get("team") or {}).get("displayName", "Away")
            match_title = f"{home_name} — {away_name}"

            matches_db[event_id] = {"status": "pending", "match": match_title}
            seen_names.add(match_title.lower())
            updated = True

            msg = (
                f"🚪 <b>Стук в дверь — ТБ 0.5 в матче (0:0)</b>\n"
                f"🏆 {league_name}\n"
                f"🔥 <b>{match_title}</b>\n"
                f"⏱ Минута: <b>{elapsed}'</b>\n"
                f"🎯 В створ: <b>{shots_on_target}</b> | Всего ударов: <b>{total_shots}</b>\n"
                f"🚩 Угловые: <b>{corners}</b> | ⚡️ Индекс: <b>{activity_index}</b>"
                f"{parse_prematch_odds(comp)}"
                f"{format_stats_line(state_data)}"
            )
            send_telegram(msg)

    # 3. Сканируем SofaScore (U20, Индонезия, Азербайджан и редкие лиги)
    for sev in sofa_events:
        sofa_id = f"sofa_{sev.get('id')}"
        if sofa_id in matches_db:
            continue
        if (sev.get("status") or {}).get("code") != 6:
            continue
        start_ts = (sev.get("time") or {}).get("currentPeriodStartTimestamp")
        if not start_ts:
            continue
        elapsed = int((datetime.datetime.now(datetime.timezone.utc).timestamp() - start_ts) // 60)
        if not (MIN_MINUTE <= elapsed <= MAX_MINUTE):
            continue
        if int((sev.get("homeScore") or {}).get("current", 0) or 0) != 0 or int((sev.get("awayScore") or {}).get("current", 0) or 0) != 0:
            continue
        if (sev.get("homeRedCards") or 0) + (sev.get("awayRedCards") or 0) > 0:
            continue

        home_name = (sev.get("homeTeam") or {}).get("name", "Home")
        away_name = (sev.get("awayTeam") or {}).get("name", "Away")
        match_title = f"{home_name} — {away_name}"
        if match_title.lower() in seen_names:
            continue

        total_shots, shots_on_target, corners = get_sofa_stats(sev.get("id"))
        if shots_on_target < MIN_SHOTS_ON_TARGET or total_shots < MIN_TOTAL_SHOTS:
            continue

        activity_index = round((total_shots + shots_on_target + corners * 0.5) / max(elapsed, 1), 2)
        if activity_index >= MIN_ACTIVITY_INDEX:
            league_slug = (sev.get("tournament") or {}).get("slug", "sofascore-live")
            matches_db[sofa_id] = {"status": "pending", "match": match_title}
            seen_names.add(match_title.lower())
            updated = True

            msg = (
                f"🚪 <b>Стук в дверь — ТБ 0.5 в матче (0:0) [Sofa]</b>\n"
                f"🏆 {league_slug}\n"
                f"🔥 <b>{match_title}</b>\n"
                f"⏱ Минута: <b>{elapsed}'</b>\n"
                f"🎯 В створ: <b>{shots_on_target}</b> | Всего ударов: <b>{total_shots}</b>\n"
                f"🚩 Угловые: <b>{corners}</b> | ⚡️ Индекс: <b>{activity_index}</b>"
                f"{format_stats_line(state_data)}"
            )
            send_telegram(msg)

    if updated:
        save_state(state_data)

if __name__ == "__main__":
    main()
