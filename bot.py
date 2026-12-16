import os
import json
import requests
from concurrent.futures import ThreadPoolExecutor

TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]

STATE_FILE = "sent_matches.json"
ESPN_HOST = "".join(["site.api.", "espn", ".com"])
TG_HOST = "".join(["api.", "telegram", ".org"])

LEAGUES = [
    "all",
    "eng.1", "eng.2", "eng.3",
    "esp.1", "esp.2",
    "ita.1", "ita.2",
    "ger.1", "ger.2",
    "fra.1", "fra.2",
    "uefa.champions", "uefa.europa", "uefa.europa.conf",
    "ned.1", "ned.2",
    "bel.1", "bel.2",
    "por.1", "por.2",
    "tur.1", "tur.2",
    "sco.1", "sco.2",
    "gre.1", "aut.1", "sui.1",
    "den.1", "swe.1", "nor.1",
    "pol.1", "cze.1", "cro.1", "rou.1", "isr.1", "cyp.1",
    "aus.1", "jpn.1", "kor.1", "sau.1",
    "usa.1", "mex.1",
    "bra.1", "arg.1", "col.1", "chi.1", "per.1",
    "conmebol.libertadores", "conmebol.sudamericana",
]

def load_state():
    default_state = {"matches": {}, "wins": 0, "losses": 0}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    default_state["matches"] = {
                        str(mid): {"status": "old"} for mid in data
                    }
                    return default_state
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
    if len(matches) > 200:
        keys = list(matches.keys())[-200:]
        state["matches"] = {k: matches[k] for k in keys}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def send_telegram(text):
    try:
        url = f"https://{TG_HOST}/bot{TG_TOKEN}/sendMessage"
        requests.post(
            url,
            json={"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"},
            timeout=10,
        )
    except Exception as e:
        print("Ошибка отправки:", e)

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
            return None, ""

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

        odds_text = "\n📊 " + " | ".join(parts) if parts else ""
        return total_line, odds_text
    except Exception:
        return None, ""
def format_stats_line(state):
    wins = state.get("wins", 0)
    losses = state.get("losses", 0)
    total = wins + losses
    if total == 0:
        return "\n📈 Статистика: <b>0✅ / 0❌ (набор базы)</b>"
    winrate = round((wins / total) * 100, 1)
    return f"\n📈 Статистика: <b>{wins}✅ / {losses}❌ ({winrate}%)</b>"

def check_first_half_goal(comp, home, away):
    for detail in comp.get("details") or []:
        if isinstance(detail, dict) and detail.get("scoringPlay") is True:
            clock_val = (detail.get("clock") or {}).get("value", 0)
            if clock_val <= 3600:
                return True
    goals_h = int(home.get("score", 0) or 0)
    goals_a = int(away.get("score", 0) or 0)
    return (goals_h + goals_a) > 0

def fetch_all_events():
    events_by_id = {}

    def get_league(league):
        try:
            url = f"https://{ESPN_HOST}/apis/site/v2/sports/soccer/{league}/scoreboard"
            res = requests.get(url, timeout=8)
            if res.status_code == 200:
                return res.json().get("events") or []
        except Exception:
            pass
        return []

    with ThreadPoolExecutor(max_workers=15) as executor:
        for ev_list in executor.map(get_league, LEAGUES):
            for ev in ev_list:
                if isinstance(ev, dict) and ev.get("id"):
                    events_by_id[str(ev.get("id"))] = ev

    return events_by_id


def check_matches():
    state_data = load_state()
    matches_db = state_data["matches"]

    events_by_id = fetch_all_events()
    if not events_by_id:
        return

    updated = False

    for mid, info in list(matches_db.items()):
        if not isinstance(info, dict) or info.get("status") != "pending":
            continue

        ev = events_by_id.get(mid)
        if not ev:
            continue

        status = ev.get("status") or {}
        game_state = (status.get("type") or {}).get("state", "")
        status_name = (status.get("type") or {}).get("name", "")
        period = status.get("period", 0)

        competitions = ev.get("competitions") or []
        if not competitions or not isinstance(competitions[0], dict):
            continue
        comp = competitions[0]
        competitors = comp.get("competitors") or []
        if len(competitors) < 2:
            continue

        home = competitors[0] if competitors[0].get("homeAway") == "home" else competitors[1]
        away = competitors[1] if competitors[0].get("homeAway") == "home" else competitors[0]

        if period == 1 or status_name == "STATUS_HALFTIME":
            if check_first_half_goal(comp, home, away):
                info["status"] = "win"
                state_data["wins"] += 1
                updated = True
            elif status_name == "STATUS_HALFTIME":
                info["status"] = "loss"
                state_data["losses"] += 1
                updated = True
        elif period >= 2 or game_state == "post":
            if check_first_half_goal(comp, home, away):
                info["status"] = "win"
                state_data["wins"] += 1
            else:
                info["status"] = "loss"
                state_data["losses"] += 1
            updated = True

    for event_id, ev in events_by_id.items():
        if event_id in matches_db:
            continue

        status = ev.get("status") or {}
        game_state = (status.get("type") or {}).get("state", "")
        period = status.get("period", 0)
        clock_sec = status.get("clock", 0)

        if game_state != "in" or period != 1:
            continue

        elapsed = int(clock_sec // 60)
        if not (20 <= elapsed <= 32):
            continue

        competitions = ev.get("competitions") or []
        if not competitions or not isinstance(competitions[0], dict):
            continue
        comp = competitions[0]

        competitors = comp.get("competitors") or []
        if len(competitors) < 2:
            continue

        home = competitors[0] if competitors[0].get("homeAway") == "home" else competitors[1]
        away = competitors[1] if competitors[0].get("homeAway") == "home" else competitors[0]

        goals_h = int(home.get("score", 0) or 0)
        goals_a = int(away.get("score", 0) or 0)
        if goals_h != 0 or goals_a != 0:
            continue

        shots_on_target = get_stat_val(home, ["shotsOnTarget"]) + get_stat_val(away, ["shotsOnTarget"])
        total_shots = get_stat_val(home, ["totalShots"]) + get_stat_val(away, ["totalShots"])
        corners = get_stat_val(home, ["wonCorners"]) + get_stat_val(away, ["wonCorners"])

        red_cards = get_stat_val(home, ["redCards", "redCard"]) + get_stat_val(away, ["redCards", "redCard"])
        for detail in comp.get("details") or []:
            if isinstance(detail, dict):
                if detail.get("redCard") is True:
                    red_cards += 1
                d_type = (detail.get("type") or {}).get("text", "").lower()
                if "red card" in d_type:
                    red_cards += 1

        activity_index = round((total_shots + corners) / max(elapsed, 1), 2)

                total_line, odds_text = parse_prematch_odds(comp)
        if total_line is not None and float(total_line) < 2.5:
            continue

        if shots_on_target >= 1 and total_shots >= 5 and activity_index >= 0.35 and red_cards == 0:
            league_name = (ev.get("season") or {}).get("slug", "")
            home_name = (home.get("team") or {}).get("displayName", "Home")
            away_name = (away.get("team") or {}).get("displayName", "Away")

            matches_db[event_id] = {
                "status": "pending",
                "match": f"{home_name} — {away_name}"
            }
            updated = True

            stats_text = format_stats_line(state_data)



        

            msg = (
                f"⚽ <b>Сигнал на гол в 1-м тайме (0:0)</b>\n"
                f"🏆 {league_name}\n"
                f"🔥 <b>{home_name} — {away_name}</b>\n"
                f"⏱ Минута: <b>{elapsed}'</b>\n"
                f"🎯 В створ: <b>{shots_on_target}</b> | Всего ударов: <b>{total_shots}</b>\n"
                f"🚩 Угловые: <b>{corners}</b> | ⚡ Индекс: <b>{activity_index}</b>"
                f"{odds_text}"
                f"{stats_text}"
            )
            send_telegram(msg)

    if updated:
        save_state(state_data)

if __name__ == "__main__":
    check_matches()

    
                
                
