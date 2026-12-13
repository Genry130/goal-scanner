import os
import json
import requests

TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]

STATE_FILE = "sent_matches.json"
ESPN_HOST = "".join(["site.api.", "espn", ".com"])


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
    try:
        url = f"https://telegram.org{TG_TOKEN}/sendMessage"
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


def check_matches():
    sent_matches = load_sent()
    try:
        url = f"https://{ESPN_HOST}/apis/site/v2/sports/soccer/all/scoreboard"
        res = requests.get(url, timeout=15)
        if res.status_code != 200:
            return
        events = res.json().get("events") or []
    except Exception:
        return

    updated = False
    for ev in events:
        if not isinstance(ev, dict):
            continue

        event_id = ev.get("id")
        if not event_id or event_id in sent_matches:
            continue

        status = ev.get("status") or {}
        state = (status.get("type") or {}).get("state", "")
        period = status.get("period", 0)
        clock_sec = status.get("clock", 0)

        # Проверяем 1-й тайм и интервал с 16-й по 30-ю минуту
        if state != "in" or period != 1:
            continue

        elapsed = int(clock_sec // 60)
        if not (16 <= elapsed <= 30):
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

        # 1. Проверка красных карточек по статистике
        red_cards = get_stat_val(home, ["redCards", "redCard"]) + get_stat_val(away, ["redCards", "redCard"])

        # 2. Дополнительная проверка по событиям матча (details) — ловит прямые и 2-е жёлтые
        for detail in comp.get("details") or []:
            if isinstance(detail, dict):
                if detail.get("redCard") is True:
                    red_cards += 1
                d_type = (detail.get("type") or {}).get("text", "").lower()
                if "red card" in d_type:
                    red_cards += 1

        # Расчёт индекса активности (темп игры: удары + угловые в минуту)
        activity_index = round((total_shots + corners) / max(elapsed, 1), 2)

        # Новое условие: минимум 1 удар в створ, индекс активности >= 0.45 и 0 красных
        if shots_on_target >= 1 and activity_index >= 0.45 and red_cards == 0:
            sent_matches.add(event_id)
            updated = True

            league_name = (ev.get("season") or {}).get("slug", "Unknown League")
            home_name = (home.get("team") or {}).get("displayName", "Home")
            away_name = (away.get("team") or {}).get("displayName", "Away")
            _, odds_text = parse_prematch_odds(comp)

            msg = (
                f"⚽ <b>Сигнал на гол в 1-м тайме (0:0)</b>\n"
                f"🏆 {league_name}\n"
                f"🔥 <b>{home_name} — {away_name}</b>\n"
                f"⏱ Минута: <b>{elapsed}'</b>\n"
                f"🎯 В створ: <b>{shots_on_target}</b> | Всего ударов: <b>{total_shots}</b>\n"
                f"🚩 Угловые: <b>{corners}</b> | ⚡ Индекс: <b>{activity_index}</b>"
                f"{odds_text}"
            )
            send_telegram(msg)

    if updated:
        save_sent(sent_matches)


if __name__ == "__main__":
    check_matches()


    
