#!/usr/bin/env python3
"""Комната фокус-группы: экран ведущего и телефоны участников.

Запуск из этой папки:
    python3 serve_focus.py
Общий экран — /host, для него нужен код. Подсказки ведущего — /lead, без кода. Участники
открывают адрес на экране и вводят имя. Для телефона вне локальной сети адрес
берётся из ответы/public-url.txt или из переменной PUBLIC_URL.
"""

from __future__ import annotations

import csv
import hmac
import json
import os
import random
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from qrcodegen import QrCode

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "ответы"
ROOM_PATH = DATA / "room.json"
CSV_PATH = DATA / "answers.csv"
PUBLIC_URL_PATH = DATA / "public-url.txt"
HOST_KEY = os.environ.get("HOST_KEY", "").strip()
LOCK = threading.Lock()
PORT = int(os.environ.get("PORT", "8765"))
NONE = "Ни один из этих пунктов"

SKIP = "Затрудняюсь ответить"

STEPS = [
    {
        "label": "1",
        "title": "Что для вас ближе всего к «подходящей работе»?",
        "hostNote": "Когда появится диаграмма, спросите: как Вы поймёте, что работа подходит, и какой признак назовёте первым?",
        "hint": "Выберите один вариант.",
        "mode": "single",
        "key": "suitable",
        "options": [
            "Хорошая зарплата",
            "Удобный график и формат",
            "Интересные задачи и рост",
            "Хороший коллектив и руководство",
            "Стабильность и гарантии",
        ],
    },
    {
        "label": "2",
        "title": "Чем воспользуетесь для поиска вакансий?",
        "hostNote": "Когда появится диаграмма, спросите, с чего Вы начали бы поиск и какому источнику доверяете больше. Длинную полосу читайте как более высокий приоритет, не только как первое место.",
        "hint": "Нажмите варианты по порядку. Первый выбранный — Ваш первый приоритет. Повторное нажатие снимает пункт.",
        "mode": "rank",
        "key": "channels",
        "exclusive": SKIP,
        "options": [
            "Сайты с вакансиями",
            "Соцсети и Telegram",
            "Знакомые и родственники",
            "Сайт или соцсети работодателя",
            "Центр занятости",
            "Вуз, ярмарки, стажировки",
            "Местные чаты и объявления",
            "Кадровое агентство",
            "Напишу в компанию напрямую",
            SKIP,
        ],
    },
    {
        "label": "3",
        "title": "С какими трудностями можете столкнуться при поиске?",
        "hostNote": "Когда появится диаграмма, спросите, какая трудность серьёзнее. Если уже искали, попросите пример.",
        "hint": "Выберите не больше четырёх.",
        "mode": "multi",
        "key": "difficulties",
        "maxSelect": 4,
        "exclusive": SKIP,
        "options": [
            "Мало подходящих вакансий",
            "В вакансиях низкая зарплата",
            "Непонятно, что за работодатель",
            "Не хватает опыта",
            "Не подходит график или место",
            "Долго нет ответа",
            "В объявлении одно, по факту другое",
            "Без знакомых сложно устроиться",
            SKIP,
        ],
    },
    {
        "label": "4",
        "title": "Какие факторы важны при выборе работы?",
        "hostNote": "Попросите отметить не больше четырёх пунктов. Обсуждение начните после выбора.",
        "hint": "Выберите не больше четырёх.",
        "mode": "multi",
        "key": "factors",
        "maxSelect": 4,
        "exclusive": SKIP,
        "options": [
            "Размер заработной платы",
            "Удобный график и формат",
            "Обучение и карьерный рост",
            "Коллектив",
            "Отношение руководства",
            "Стабильность работодателя",
            "Социальные гарантии",
            "Местоположение",
            "Содержание работы",
            SKIP,
        ],
    },
    {
        "label": "5",
        "title": "Какую роль зарплата играет в решении принять предложение?",
        "hostNote": "Когда появится диаграмма, спросите, какая зарплата для Вас подходящая и смотрите ли Вы вакансию без суммы.",
        "hint": "Выберите один вариант. Сумму называть не нужно.",
        "mode": "single",
        "key": "salary_role",
        "options": [
            "Без устраивающей зарплаты не смотрю",
            "Зарплата важна, но другое может перевесить",
            "Рассмотрю и вакансию без указанной суммы",
            "Зарплата для меня не главный довод",
            SKIP,
        ],
    },
    {
        "label": "6",
        "title": "От чего в первую очередь откажетесь ради более высокой зарплаты?",
        "hostNote": "Когда появится диаграмма, спросите, от чего Вы не откажетесь даже ради более высоких денег.",
        "hint": "Выберите один вариант.",
        "mode": "single",
        "key": "tradeoff",
        "options": [
            "От удобного графика и формата",
            "От близкого расположения",
            "От привычного коллектива",
            "От обучения и карьерного роста",
            "Ни от чего из этого не откажусь",
        ],
    },
    {
        "label": "7",
        "title": "По каким признакам работодателю можно доверять?",
        "hostNote": "Когда появится диаграмма, спросите, на что Вы смотрите в объявлении, что хотите знать о компании и о собеседовании.",
        "hint": "Выберите не больше четырёх.",
        "mode": "multi",
        "key": "trust",
        "maxSelect": 4,
        "exclusive": SKIP,
        "options": [
            "Зарплата и условия написаны прямо",
            "Понятно, что за компания",
            "Понятные обязанности",
            "Официальное оформление",
            "Отзывы сотрудников",
            "На собеседовании говорят конкретно",
            "Не торопят с ответом",
            "Знакомые это подтверждают",
            SKIP,
        ],
    },
    {
        "label": "8",
        "title": "Из-за чего откажетесь, даже если зарплата устраивает?",
        "hostNote": "Когда появится диаграмма, спросите, какое условие для Вас неприемлемо и какой признак Вас насторожил бы.",
        "hint": "Выберите не больше четырёх.",
        "mode": "multi",
        "key": "refuse",
        "maxSelect": 4,
        "exclusive": SKIP,
        "options": [
            "Серая зарплата или штрафы",
            "Грубость и давление",
            "Обязанности не совпадают с объявлением",
            "Нет оформления",
            "Переработки без согласия",
            "Токсичный коллектив",
            "Требуют решить сразу",
            "Непонятные удержания из зарплаты",
            SKIP,
        ],
    },
    {
        "label": "9",
        "title": "Как возможности в Кировской области влияют на планы?",
        "hostNote": "Когда появится диаграмма, спросите, что Вы выбираете: свой город, другой регион или удалённую работу, и что на это влияет.",
        "hint": "Выберите один вариант.",
        "mode": "single",
        "key": "plans",
        "options": [
            "Ищу в своём городе или районе",
            "Ищу по Кировской области",
            "Готов переехать в другой регион",
            "Хочу удалённую работу",
            "Пока не решил",
        ],
    },
    {
        "label": "10",
        "title": "На какую из этих вакансий вы скорее откликнетесь?",
        "hostNote": "Когда появится диаграмма, спросите, почему не остальные. Напомните: три карточки с hh.ru на 17 ноября 2026, удалёнка — 8 декабря 2026. У Пятёрочки сумма до вычета налогов, у остальных — на руки. На картинке Доксинбокса «Киров» — это регион поиска, работа удалённая.",
        "hint": "Выберите одну карточку.",
        "source": "Суммы с карточек hh.ru: Киров, 17 ноября 2026; удалёнка, 8 декабря 2026.",
        "mode": "single",
        "key": "ad",
        "options": [
            "Яндекс.Еда, курьер, до 190 000 ₽",
            "Пятёрочка, склад, 80 000–140 000 ₽",
            "Снежная Королева, продавец, 70 000–90 000 ₽",
            "Доксинбокс, удалённо, 60 000–80 000 ₽",
        ],
        "cards": [
            {
                "value": "Яндекс.Еда, курьер, до 190 000 ₽",
                "image": "/vacancies/yandex.png",
                "title": "Курьер (маленькие заказы)",
                "employer": "Яндекс.Еда",
                "salary": "до 190 000 ₽",
                "payNote": "на руки за месяц",
                "facts": "Без опыта. Гибкий график, выплаты ежедневно.",
            },
            {
                "value": "Пятёрочка, склад, 80 000–140 000 ₽",
                "image": "/vacancies/pyaterochka.jpg",
                "title": "Кладовщик на приёмку товара",
                "employer": "Пятёрочка, распределительный центр",
                "salary": "80 000–140 000 ₽",
                "payNote": "до вычета налогов",
                "facts": "Без опыта. Склад, физический труд, оформление по ТК.",
            },
            {
                "value": "Снежная Королева, продавец, 70 000–90 000 ₽",
                "image": "/vacancies/snow.png",
                "title": "Продавец-консультант (ТЦ Макси)",
                "employer": "Снежная Королева",
                "salary": "70 000–90 000 ₽",
                "payNote": "на руки за месяц",
                "facts": "Без опыта. Частичная занятость, смена 8, 10 или 12 часов.",
            },
            {
                "value": "Доксинбокс, удалённо, 60 000–80 000 ₽",
                "image": "/vacancies/doxinbox.png",
                "title": "Специалист по назначению встреч",
                "employer": "Доксинбокс, удалённо",
                "salary": "60 000–80 000 ₽",
                "payNote": "на руки за месяц",
                "facts": "Без опыта. Полный день, пять через два, выплаты два раза в месяц.",
            },
        ],
    },
]

ANSWER_KEYS = [
    "suitable",
    "channels",
    "difficulties",
    "factors",
    "salary_role",
    "tradeoff",
    "trust",
    "refuse",
    "plans",
    "ad",
]
COLUMNS = ["id", "name", *ANSWER_KEYS]


def fresh_room() -> dict:
    return {
        "code": f"{random.randint(1000, 9999)}",
        "phase": "lobby",
        "step": 0,
        "players": [],
        "seq": 0,
    }


def load_room() -> dict:
    if ROOM_PATH.exists():
        data = json.loads(ROOM_PATH.read_text(encoding="utf-8"))
        data.setdefault("players", [])
        data.setdefault("phase", "lobby")
        data.setdefault("step", 0)
        data.setdefault("seq", 0)
        return data
    return fresh_room()


ROOM = load_room()


def _text(value: object, limit: int = 2000) -> str:
    if not isinstance(value, str):
        raise ValueError("text")
    cleaned = " ".join(value.split())
    if len(cleaned) > limit:
        raise ValueError("long")
    return cleaned


def _many(value: object, allowed: list[str], exclusive: str | None, limit: int) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > limit:
        raise ValueError("list")
    allowed_set = set(allowed)
    out: list[str] = []
    for item in value:
        if item not in allowed_set or item in out:
            raise ValueError("item")
        out.append(item)
    if exclusive and exclusive in out and out != [exclusive]:
        raise ValueError("exclusive")
    return out


def parse_answer(step: int, body: dict) -> dict:
    spec = STEPS[step]
    mode = spec["mode"]
    if mode == "single":
        value = body.get("value")
        if value not in spec["options"]:
            raise ValueError("choice")
        return {spec["key"]: value}
    if mode == "multi":
        values = _many(
            body.get("value"),
            spec["options"],
            spec.get("exclusive"),
            int(spec.get("maxSelect", 4)),
        )
        return {spec["key"]: values}
    if mode == "rank":
        values = _many(
            body.get("value"),
            spec["options"],
            spec.get("exclusive"),
            len(spec["options"]),
        )
        return {spec["key"]: values}
    raise ValueError("spec")


def _csv_cell(value: object, numbered: bool = False) -> str:
    if isinstance(value, list):
        if numbered:
            return "; ".join(f"{index}. {item}" for index, item in enumerate(value, 1))
        return "; ".join(value)
    return "" if value is None else str(value)


def write_csv() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        rank_keys = {item["key"] for item in STEPS if item["mode"] == "rank"}
        for player in ROOM["players"]:
            answers = player.get("answers", {})
            row = {"id": player["id"], "name": player["name"]}
            for key in ANSWER_KEYS:
                row[key] = _csv_cell(answers.get(key, ""), numbered=key in rank_keys)
            writer.writerow(row)


def persist() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    ROOM_PATH.write_text(json.dumps(ROOM, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv()


def question_public(step: int) -> dict:
    spec = STEPS[step]
    return {
        "label": spec.get("label", ""),
        "title": spec["title"],
        "hint": spec.get("hint", ""),
        "mode": spec["mode"],
        "options": spec.get("options", []),
        "cards": spec.get("cards", []),
        "source": spec.get("source", ""),
        "exclusive": spec.get("exclusive", ""),
        "maxSelect": len(spec["options"]) if spec["mode"] == "rank" else int(spec.get("maxSelect", 1 if spec["mode"] == "single" else 4)),
    }


def same_answer(spec: dict, left: dict, right: dict) -> bool:
    key = spec["key"]
    a = left.get(key)
    b = right.get(key)
    if spec["mode"] == "multi":
        return sorted(a or []) == sorted(b or []) and bool(a)
    if spec["mode"] == "rank":
        return bool(a) and a == b
    return bool(a) and a == b


def chart_for(step: int) -> tuple[list[dict], int]:
    spec = STEPS[step]
    if spec["mode"] == "rank":
        return _rank_chart(spec, step)
    counts = {option: 0 for option in spec["options"]}
    answered = 0
    for player in ROOM["players"]:
        if not player_answered(player, step):
            continue
        answered += 1
        value = player["answers"].get(spec["key"])
        if spec["mode"] == "single":
            if value in counts:
                counts[value] += 1
        elif isinstance(value, list):
            for item in value:
                if item in counts:
                    counts[item] += 1
    chart = [{"label": option, "count": counts[option]} for option in spec["options"]]
    return chart, answered


def _rank_chart(spec: dict, step: int) -> tuple[list[dict], int]:
    exclusive = spec.get("exclusive")
    first = {option: 0 for option in spec["options"]}
    ranked = {option: 0 for option in spec["options"]}
    rank_sum = {option: 0 for option in spec["options"]}
    score = {option: 0.0 for option in spec["options"]}
    answered = 0
    for player in ROOM["players"]:
        if not player_answered(player, step):
            continue
        answered += 1
        value = player["answers"].get(spec["key"])
        if not isinstance(value, list):
            continue
        if exclusive and value == [exclusive]:
            ranked[exclusive] += 1
            score[exclusive] += 1.0
            continue
        for index, item in enumerate(value):
            if item not in score:
                continue
            place = index + 1
            ranked[item] += 1
            rank_sum[item] += place
            score[item] += 1.0 / place
            if place == 1:
                first[item] += 1
    chart = []
    for option in spec["options"]:
        mean = round(rank_sum[option] / ranked[option], 2) if ranked[option] and option != exclusive else None
        chart.append({
            "label": option,
            "count": first[option],
            "ranked": ranked[option],
            "score": round(score[option], 4),
            "mean": mean,
            "skip": option == exclusive,
        })
    chart.sort(key=lambda item: item["score"], reverse=True)
    return chart, answered


def match_names(player: dict, step: int) -> list[str]:
    spec = STEPS[step]
    if not player_answered(player, step):
        return []
    names = []
    for other in ROOM["players"]:
        if other["id"] == player["id"] or not player_answered(other, step):
            continue
        if same_answer(spec, player["answers"], other["answers"]):
            names.append(other["name"])
    return names


def player_answered(player: dict, step: int) -> bool:
    return player.get("done_step", -1) >= step


def find_player(token: str) -> dict | None:
    for player in ROOM["players"]:
        if player["token"] == token:
            return player
    return None


def stage_script() -> list[dict]:
    stages = [{
        "label": "Старт",
        "title": "Круг знакомства",
        "note": "Попросите участников отсканировать QR и ввести имя. Пока ждёте, проведите круг: как к Вам обращаться, чем Вы заняты и был ли у Вас опыт поиска. Если опыта нет, спросите об ожиданиях. Когда все вошли, на главном экране нажмите «Начать».",
    }]
    for spec in STEPS:
        note = spec.get("hostNote", "")
        if spec["mode"] == "multi":
            note += " Сумма долей на диаграмме может быть больше 100%."
        if spec["mode"] == "rank":
            note += " В подписи полосы: сколько поставили пункт первым, сколько вообще отметили и какой у них средний номер."
        stages.append({
            "label": "Вопрос " + str(spec.get("label", "")),
            "title": spec["title"],
            "note": note,
        })
    stages.append({
        "label": "Итог",
        "title": "Закройте обсуждение",
        "note": "Подведите итог по диаграммам. Напомните, что цифры относятся только к этой группе. Скачайте таблицу ответов, пока страница открыта.",
    })
    return stages


def live_stage() -> int:
    if ROOM["phase"] == "lobby":
        return 0
    if ROOM["phase"] == "done":
        return len(STEPS) + 1
    return ROOM["step"] + 1


def _answer_text(spec: dict, value: object) -> str:
    if value is None or value == "" or value == []:
        return ""
    if isinstance(value, list):
        if spec["mode"] == "rank":
            return " · ".join(f"{index}. {item}" for index, item in enumerate(value, 1))
        return ", ".join(str(item) for item in value)
    return str(value)


def cue_people() -> list[dict]:
    people = []
    for player in ROOM["players"]:
        done = player.get("done_step", -1)
        stored = player.get("answers", {})
        lines = [""]
        summary = []
        for index, spec in enumerate(STEPS):
            text = "" if done < index else _answer_text(spec, stored.get(spec["key"]))
            lines.append(text)
            if text:
                summary.append(f"{spec.get('label', index + 1)}. {text}")
        lines.append("\n".join(summary))
        people.append({"name": player["name"], "answers": lines})
    return people


def cue_state() -> dict:
    return {
        "role": "cue",
        "phase": ROOM["phase"],
        "step": ROOM["step"],
        "liveStage": live_stage(),
        "script": stage_script(),
        "players": cue_people(),
    }


def host_state() -> dict:
    phase = ROOM["phase"]
    step = ROOM["step"]
    players = []
    entries = []
    for player in ROOM["players"]:
        answered = phase in ("answer", "reveal", "done") and player_answered(player, step if phase != "done" else len(STEPS) - 1)
        if phase == "done":
            answered = player.get("done_step", -1) >= len(STEPS) - 1
        players.append({"name": player["name"], "answered": answered, "id": player["id"]})
        if phase in ("reveal", "done"):
            entries.append({"name": player["name"], "answers": player.get("answers", {})})
    payload = {
        "role": "host",
        "code": ROOM["code"],
        "phase": phase,
        "step": step,
        "stepCount": len(STEPS),
        "joinUrl": join_url(),
        "players": players,
        "question": question_public(step) if phase in ("answer", "reveal") else None,
    }
    if phase in ("answer", "reveal"):
        chart, answered = chart_for(step)
        payload["chart"] = chart
        payload["answeredCount"] = answered
    if phase == "reveal":
        payload["entries"] = [
            {"name": item["name"], "current": current_answer(item["answers"], step)}
            for item in entries
        ]
    if phase == "done":
        payload["rows"] = entries
        payload["charts"] = []
        for index, spec in enumerate(STEPS):
            chart, answered = chart_for(index)
            payload["charts"].append({
                "label": spec.get("label", str(index + 1)),
                "title": spec["title"],
                "mode": spec["mode"],
                "chart": chart,
                "answered": answered,
            })
    return payload


def current_answer(answers: dict, step: int) -> dict:
    spec = STEPS[step]
    value = answers.get(spec["key"]) if spec["mode"] != "text" else answers.get(spec["textKey"])
    text = answers.get(spec["textKey"], "") if spec.get("textKey") and spec["mode"] != "text" else ""
    return {"value": value, "text": text}


def player_state(token: str) -> dict | None:
    player = find_player(token)
    if player is None:
        return None
    phase = ROOM["phase"]
    step = ROOM["step"]
    answered = phase in ("answer", "reveal") and player_answered(player, step)
    show_question = phase == "answer" and not answered
    payload = {
        "role": "player",
        "name": player["name"],
        "phase": phase,
        "step": step,
        "stepCount": len(STEPS),
        "playerCount": len(ROOM["players"]),
        "answered": answered,
        "question": question_public(step) if show_question else None,
    }
    if answered:
        spec = STEPS[step]
        payload["myAnswer"] = player["answers"].get(spec["key"])
        payload["answerMode"] = spec["mode"]
        payload["matchNames"] = match_names(player, step)
    return payload


def join(name: str) -> dict:
    cleaned = _text(name, 16)
    if not cleaned:
        raise ValueError("name")
    base = cleaned
    taken = {item["name"] for item in ROOM["players"]}
    if base in taken:
        number = 2
        while f"{base} {number}" in taken:
            number += 1
        cleaned = f"{base} {number}"
    ROOM["seq"] += 1
    token = f"{ROOM['seq']}-{random.randrange(16**8):08x}"
    ROOM["players"].append({
        "id": ROOM["seq"],
        "token": token,
        "name": cleaned,
        "answers": {},
        "done_step": -1,
        "joined": datetime.now().isoformat(timespec="seconds"),
    })
    persist()
    return {"token": token, "name": cleaned}


def submit(token: str, body: dict) -> None:
    player = find_player(token)
    if player is None:
        raise ValueError("token")
    if ROOM["phase"] != "answer":
        raise ValueError("phase")
    parsed = parse_answer(ROOM["step"], body)
    player["answers"].update(parsed)
    player["done_step"] = ROOM["step"]
    persist()


def host_action(action: str) -> None:
    phase = ROOM["phase"]
    if action == "start" and phase == "lobby" and ROOM["players"]:
        ROOM["phase"] = "answer"
        ROOM["step"] = 0
    elif action == "next" and phase in ("answer", "reveal"):
        if phase == "answer" and not any(player_answered(player, ROOM["step"]) for player in ROOM["players"]):
            raise ValueError("action")
        if ROOM["step"] + 1 >= len(STEPS):
            ROOM["phase"] = "done"
        else:
            ROOM["step"] += 1
            ROOM["phase"] = "answer"
    else:
        raise ValueError("action")
    persist()


def lan_ip() -> str:
    try:
        route = subprocess.check_output(["route", "-n", "get", "default"], text=True)
        iface = ""
        for line in route.splitlines():
            if "interface:" in line:
                iface = line.split(":")[-1].strip()
        if not iface:
            return ""
        return subprocess.check_output(["ipconfig", "getifaddr", iface], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


JOIN_IP = lan_ip()


def join_url() -> str:
    public = os.environ.get("PUBLIC_URL", "").strip()
    if not public:
        public = os.environ.get("RENDER_EXTERNAL_URL", "").strip()
    if not public and PUBLIC_URL_PATH.exists():
        public = PUBLIC_URL_PATH.read_text(encoding="utf-8").strip()
    public = public.rstrip("/")
    if public.startswith(("http://", "https://")):
        return public
    host = JOIN_IP or "127.0.0.1"
    return f"http://{host}:{PORT}"


def qr_svg(text: str) -> bytes:
    qr = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    border = 4
    side = qr.get_size()
    size = side + border * 2
    rows: list[str] = []
    for y in range(side):
        x = 0
        while x < side:
            if not qr.get_module(x, y):
                x += 1
                continue
            start = x
            x += 1
            while x < side and qr.get_module(x, y):
                x += 1
            rows.append(
                f'<rect x="{start + border}" y="{y + border}" width="{x - start}" height="1"/>'
            )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#fff"/>'
        f'<g fill="#000">{"".join(rows)}</g></svg>'
    )
    return svg.encode("utf-8")


def host_ok(value: object) -> bool:
    if not isinstance(value, str) or not HOST_KEY:
        return False
    return hmac.compare_digest(value.encode(), HOST_KEY.encode())


def public_file(url_path: str) -> Path | None:
    if url_path in ("/", "/index.html", "/host", "/play", "/lead"):
        return ROOT / "мини-тест.html"
    prefix = "/vacancies/"
    if not url_path.startswith(prefix):
        return None
    name = url_path[len(prefix):]
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    root = (ROOT / "vacancies").resolve()
    candidate = (root / name).resolve()
    if root not in candidate.parents or not candidate.is_file():
        return None
    if candidate.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        return None
    return candidate


class Handler(BaseHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, code: int, payload: object) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 100_000:
            raise ValueError("size")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("object")
        return body

    def _file(self, path: Path) -> None:
        kind = {
            ".html": "text/html; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
        }.get(path.suffix.lower(), "application/octet-stream")
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        path = unquote(urlparse(self.path).path)
        if path == "/api/cue":
            with LOCK:
                payload = cue_state()
            self._json(200, payload)
            return
        if path == "/api/state":
            query = parse_qs(urlparse(self.path).query)
            token = unquote((query.get("token") or [""])[0])
            key = unquote((query.get("host") or [""])[0])
            with LOCK:
                if token:
                    payload = player_state(token)
                    if payload is None:
                        self._json(401, {"error": "token"})
                        return
                elif host_ok(key):
                    payload = host_state()
                else:
                    self._json(401, {"error": "host"})
                    return
            self._json(200, payload)
            return
        if path == "/qr.svg":
            raw = qr_svg(join_url())
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/answers.csv":
            query = parse_qs(urlparse(self.path).query)
            key = unquote((query.get("host") or [""])[0])
            if not host_ok(key):
                self._json(401, {"error": "host"})
                return
            with LOCK:
                raw = CSV_PATH.read_bytes() if CSV_PATH.exists() else b""
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="answers.csv"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        file_path = public_file(path)
        if file_path is None:
            self.send_error(404)
            return
        self._file(file_path)

    def do_POST(self) -> None:
        path = unquote(urlparse(self.path).path)
        try:
            body = self._read()
            with LOCK:
                if path == "/api/join":
                    result = join(str(body.get("name", "")))
                elif path == "/api/answer":
                    submit(str(body.get("token", "")), body)
                    result = {"ok": True}
                elif path == "/api/host":
                    if not host_ok(str(body.get("host", ""))):
                        self._json(401, {"error": "host"})
                        return
                    host_action(str(body.get("action", "")))
                    result = {"ok": True}
                else:
                    self.send_error(404)
                    return
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "bad"})
            return
        self._json(200, result)

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))


def main() -> None:
    global HOST_KEY
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, OSError):
        pass
    DATA.mkdir(parents=True, exist_ok=True)
    if not HOST_KEY:
        HOST_KEY = f"{random.randint(1000, 9999)}"
    with LOCK:
        persist()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("Фокус-группа")
    print(f"Код ведущего: {HOST_KEY}")
    print(f"Экран для зала: http://127.0.0.1:{PORT}/host")
    print(f"Подсказки ведущего: {join_url()}/lead")
    print(f"Телефоны: {join_url()}")
    print(f"Ответы: {CSV_PATH}")
    print("Остановка: Ctrl+C")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nСервер остановлен. Файл ответов на месте.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
