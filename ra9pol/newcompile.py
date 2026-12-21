#!/usr/bin/env python3
"""
Компилятор тестов (.txt) -> questions.js

Запуск:
    python compile_questions.py gistotest_nervnaya_sistema.txt
    python compile_questions.py in.txt -o questions.js -t "Нервная Система"
    python compile_questions.py in.txt --img-ext .png --img-dir img/

Формат входного файла:
    # комментарий (строки с # игнорируются)
    <imgrequired source="имя_картинки">      <- необязательно, перед <question>
    <question> 11-1. Текст вопроса
    <variant> вариант
    <variant> (TRUE) правильный вариант

    <matching> Заголовок группы
    <left key="a"> 11-63. Элемент слева
    <right key="a"> Элемент справа

Строки без тега считаются продолжением предыдущего текста (многострочные вопросы/варианты).

Структура выходного объекта:
    single:   { id, number, topic, type:"single",   text, image, options:[{text, correct}] }
    matching: { id, number, topic, type:"matching", text, image,
                left:[{id, number, text, key}], right:[{key, text}] }
    key у left указывает на правильный right с тем же key.
"""
import argparse
import json
import re
import sys

TAG = re.compile(r'^<(question|variant|matching|left|right|imgrequired)\b([^>]*)>\s*(.*)$')
ATTR = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
NUM = re.compile(r'^((?:[^\W\d_]+-)?\d+(?:-\d+)?)\.\s*')
TRUE = re.compile(r'^\(TRUE\)\s*', re.IGNORECASE)


def split_number(text):
    """'11-1. Текст' -> ('11-1', 'Текст'); без номера -> (None, text)."""
    m = NUM.match(text)
    if m:
        return m.group(1), text[m.end():].strip()
    return None, text.strip()


def parse(path, topic, img_dir="", img_ext="", first_correct=False):
    items = []          # итоговый список вопросов
    cur = None          # текущий вопрос / группа соответствия
    last = None         # последний элемент, к которому клеим продолжение строк
    pending_img = None
    warnings = []

    def finish():
        nonlocal cur, last
        if cur is not None:
            items.append(cur)
        cur, last = None, None

    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    for ln, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        m = TAG.match(line)
        if not m:
            # продолжение предыдущей строки
            if last is not None:
                last["text"] = (last["text"] + " " + line).strip()
            else:
                warnings.append(f"строка {ln}: текст вне тега: {line[:40]}")
            continue

        tag, attr_s, rest = m.group(1), m.group(2), m.group(3).strip()
        attrs = dict(ATTR.findall(attr_s))

        if tag == "imgrequired":
            pending_img = img_dir + attrs.get("source", "") + img_ext
            continue

        if tag == "question":
            finish()
            number, text = split_number(rest)
            cur = {
                "id": number or f"q{len(items) + 1}",
                "number": number,
                "topic": topic,
                "type": "single",
                "text": text,
                "image": pending_img,
                "options": [],
            }
            pending_img = None
            last = cur

        elif tag == "variant":
            if cur is None or cur["type"] != "single":
                warnings.append(f"строка {ln}: <variant> вне <question>")
                continue
            correct = bool(TRUE.match(rest))
            text = TRUE.sub("", rest).strip()
            opt = {"text": text, "correct": correct}
            cur["options"].append(opt)
            last = opt

        elif tag == "matching":
            finish()
            cur = {
                "id": None,
                "number": None,
                "topic": topic,
                "type": "matching",
                "text": rest,
                "image": pending_img,
                "left": [],
                "right": [],
            }
            pending_img = None
            last = cur

        elif tag == "left":
            if cur is None or cur["type"] != "matching":
                warnings.append(f"строка {ln}: <left> вне <matching>")
                continue
            number, text = split_number(rest)
            el = {"id": number, "number": number, "text": text, "key": attrs.get("key")}
            cur["left"].append(el)
            last = el

        elif tag == "right":
            if cur is None or cur["type"] != "matching":
                warnings.append(f"строка {ln}: <right> вне <matching>")
                continue
            el = {"key": attrs.get("key"), "text": rest}
            cur["right"].append(el)
            last = el

    finish()

    # --- постобработка и валидация ---
    for q in items:
        if q["type"] == "matching":
            nums = [e["number"] for e in q["left"] if e["number"]]
            if nums:
                q["number"] = f"{nums[0]}..{nums[-1]}"
                q["id"] = f"match-{nums[0]}-{nums[-1]}"
            else:
                q["id"] = f"match-{items.index(q) + 1}"
            lk = sorted(e["key"] for e in q["left"])
            rk = sorted(e["key"] for e in q["right"])
            if lk != rk:
                warnings.append(f"{q['id']}: ключи left {lk} не совпадают с right {rk}")
        else:
            # --first-correct: если в вопросе нет (TRUE), первый вариант считается верным
            if first_correct and q["options"] and not any(o["correct"] for o in q["options"]):
                q["options"][0]["correct"] = True
            n_true = sum(o["correct"] for o in q["options"])
            if n_true != 1:
                warnings.append(f"{q['id']}: правильных вариантов {n_true} (ожидался 1)")
            if len(q["options"]) < 2:
                warnings.append(f"{q['id']}: меньше 2 вариантов")

    return items, warnings


def main():
    ap = argparse.ArgumentParser(description="txt-тесты -> questions.js")
    ap.add_argument("input", help="входной .txt")
    ap.add_argument("-o", "--output", default="questions.js", help="выходной файл (по умолчанию questions.js)")
    ap.add_argument("-t", "--topic", default="Нервная Система", help="значение поля topic")
    ap.add_argument("--img-dir", default="", help="префикс пути к картинкам, напр. img/")
    ap.add_argument("--img-ext", default="", help="расширение картинок, напр. .png")
    ap.add_argument("--first-correct", action="store_true",
                    help="в вопросах без (TRUE) считать верным первый вариант")
    args = ap.parse_args()

    items, warnings = parse(args.input, args.topic, args.img_dir, args.img_ext, args.first_correct)

    body = json.dumps(items, ensure_ascii=False, indent=2)
    js = (
        "// Сгенерировано compile_questions.py — не править руками\n"
        f"const questions = {body};\n\n"
        "if (typeof module !== 'undefined') module.exports = questions;\n"
    )
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(js)

    n_single = sum(q["type"] == "single" for q in items)
    n_match = sum(q["type"] == "matching" for q in items)
    n_img = sum(bool(q["image"]) for q in items)
    print(f"Готово: {len(items)} элементов (single: {n_single}, matching-групп: {n_match}, с картинкой: {n_img})")
    print(f"Тематика: {args.topic} -> {args.output}")
    for w in warnings:
        print("ВНИМАНИЕ:", w, file=sys.stderr)
    if warnings:
        sys.exit(1)


if __name__ == "__main__":
    main()