import os
import json
import requests

TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]
API_FOOTBALL_KEY = os.environ["API_FOOTBALL_KEY"]

HEADERS = {"x-apisports-key": API_FOOTBALL_KEY}
STATE_FILE = "sent_matches.json"

def load_sent():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_sent(sent_set):
    with open(STATE_FILE, "w") as f:
        json.dump(list(sent_set)[-200:], f)

def send_telegram(text):
    url = "https://" + "api.telegram.org/bot" + TG_TOKEN + "/sendMessage"
    requests.post(url, json={"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}, timeout=15)

def check_matches():
    sent_matches = load_sent()
    try:
        api_url = "https://" + "v3.football.api-sports.io/fixtures?live=all"
        res = requests.get(api_url, headers=HEADERS, timeout=15).json()
        matches = res.get("response", [])
    except Exception as e:
        print("Ошибка получения матчей:", e)
        return

    updated = False
    for m in matches:
        fixture = m["fixture"]
        match_id = fixture["id"]
        elapsed = fixture["status"]["elapsed"]
        goals_h = m["goals"]["home"]
        goals_a = m["goals"]["away"]

        if elapsed and 17 <= elapsed <= 28 and goals_h == 0 and goals_a == 0 and match_id not in sent_matches:
            try:
                stats_url = "https://" + f"v3.football.api-sports.io/fixtures/statistics?fixture={match_id}"
                stats_res = requests.get(stats_url, headers=HEADERS, timeout=15).json()
                stats_data = stats_res.get("response", [])
            except Exception:
                continue

            if len(stats_data) < 2:
                continue

            shots_on_target = 0
            total_shots = 0
            corners = 0
            red_cards = 0

            for team_stats in stats_data:
                for item in team_stats.get("statistics", []):
                    t = item["type"]
                    v = item["value"] or 0
                    if t == "Shots on Goal":
                        shots_on_target += int(v)
                    elif t == "Total Shots":
                        total_shots += int(v)
                    elif t == "Corner Kicks":
                        corners += int(v)
                    elif t == "Red Cards":
                        red_cards += int(v)

            if shots_on_target >= 2 and total_shots >= 5 and corners >= 2 and red_cards == 0:
                sent_matches.add(match_id)
                updated = True
                league = f"{m['league']['country']} · {m['league']['name']}"
                teams = f"{m['teams']['home']['name']} — {m['teams']['away']['name']}"
                msg = (
                    f"⚽️ <b>Сигнал на гол в 1-м тайме (0:0)</b>\n"
                    f"🏆 {league}\n"
                    f"🔥 <b>{teams}</b>\n"
                    f"⏱ Минута: <b>{elapsed}'</b>\n"
                    f"🎯 В створ: <b>{shots_on_target}</b> | Всего ударов: <b>{total_shots}</b>\n"
                    f"🚩 Угловые: <b>{corners}</b>"
                )
                send_telegram(msg)

    if updated:
        save_sent(sent_matches)

if __name__ == "__main__":
    check_matches()
