#!/usr/bin/env python3
"""Проверка формы HTML-презентации (демо «HTML-презентация»).

Запуск:  python3 tools/check_html_form.py <папка с index.html | путь к index.html>
Вывод:   одна строка "PASS ..." или "FAIL причина; причина; ...".
Код:     0 — PASS, 1 — FAIL. Только стандартная библиотека Python 3.

Ожидаемая форма описана в demos/html-presentation/FORM.md.
"""
import os
import re
import sys
from html.parser import HTMLParser

SLIDES = 5
MAX_BYTES = 100 * 1024
URL_ATTRS = {"src", "href", "xlink:href", "srcset", "poster", "data", "action", "formaction"}
# сетевой адрес в коде: схема http/https/ws/wss/ftp (в т. ч. с экранированием «:\/\/»)
# или адрес без схемы «//host.tld»
NET_URL = re.compile(
    r"(?:https?|wss?|ftp):\\?/\\?/"
    r"|(?<![:\w\\])\\?/\\?/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}",
    re.I)
EXTERNAL = re.compile(r"^\s*((https?|wss?|ftp):)?//", re.I)


def srcset_urls(value):
    """Адреса из srcset: каждый кандидат «url [дескриптор]» через запятую."""
    return [c.strip().split()[0] for c in value.split(",") if c.strip()]


class Form(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lang = None
        self.charset = None
        self.title = None
        self._in_title = False
        self._in_script = False
        self.h1_total = 0
        self.slides = []          # [{"n": str|None, "h1": int, "h2": int}]
        self._section_stack = []  # True, если section — слайд
        self.problems = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "").strip()
        if tag == "meta":  # атрибуты meta проверяются независимо друг от друга
            if "charset" in a:
                self.charset = a["charset"].strip().lower()
            if a.get("http-equiv", "").strip().lower() == "refresh":
                self.problems.append("<meta http-equiv=\"refresh\"> (переадресация запрещена)")
        if tag == "script":
            self._in_script = True
        if tag == "title":
            self._in_title = True
            self.title = self.title or ""
        elif tag == "section":
            is_slide = "slide" in a.get("class", "").split()
            self._section_stack.append(is_slide)
            if is_slide:
                if any(self._section_stack[:-1]):
                    self.problems.append("слайд вложен в другой слайд")
                self.slides.append({"n": a.get("data-slide"), "h1": 0, "h2": 0})
        elif tag in ("h1", "h2"):
            if tag == "h1":
                self.h1_total += 1
            if self._section_stack and any(self._section_stack):
                self.slides[-1][tag] += 1
        if tag == "script" and "src" in a:
            self.problems.append(f"внешний скрипт <script src=\"{a['src']}\">")
        if tag in ("iframe", "object", "embed"):
            self.problems.append(f"запрещённый тег <{tag}>")
        if tag != "a":
            for k in URL_ATTRS & a.keys():
                urls = srcset_urls(a[k]) if k == "srcset" else [a[k]]
                if any(EXTERNAL.search(u) for u in urls):
                    self.problems.append(f"внешний ресурс <{tag} {k}=\"{a[k]}\">")
        for k, v in a.items():
            if k.startswith("on") and NET_URL.search(v):
                self.problems.append(f"сетевой адрес в обработчике {k} у <{tag}>")
        if "style" in a and re.search(r"url\(\s*['\"]?\s*(https?:)?//", a["style"], re.I):
            self.problems.append(f"внешний ресурс в style у <{tag}>")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script":
            self._in_script = False
        elif tag == "section" and self._section_stack:
            self._section_stack.pop()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_script and NET_URL.search(data):
            self.problems.append("сетевой адрес во встроенном <script>")


def find_index(path):
    if os.path.isdir(path):
        files = sorted(f for f in os.listdir(path)
                       if not f.startswith(".") and os.path.isfile(os.path.join(path, f)))
        extra = [f for f in files if f != "index.html"]
        return os.path.join(path, "index.html"), extra
    return path, []


def check(path):
    index, extra = find_index(path)
    if not os.path.isfile(index):
        return [f"нет файла {index}"]
    reasons = []
    if extra:
        reasons.append("в папке кроме index.html есть: " + ", ".join(extra))
    raw = open(index, "rb").read()
    if len(raw) > MAX_BYTES:
        reasons.append(f"файл больше {MAX_BYTES // 1024} КБ ({len(raw)} байт)")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return reasons + ["файл не в UTF-8"]
    if not re.match(r"\s*<!doctype html>", text, re.I):
        reasons.append("нет <!DOCTYPE html> в начале")
    p = Form()
    p.feed(text)
    p.close()
    if not p.lang:
        reasons.append("у <html> нет lang")
    if p.charset != "utf-8":
        reasons.append("нет <meta charset=\"utf-8\">")
    if not (p.title or "").strip():
        reasons.append("пустой или отсутствующий <title>")
    if re.search(r"@import|url\(\s*['\"]?\s*(https?:)?//", text, re.I):
        reasons.append("внешний ресурс в CSS (@import или url(http…))")
    if len(p.slides) != SLIDES:
        reasons.append(f"слайдов <section class=\"slide\">: {len(p.slides)}, нужно {SLIDES}")
    for i, s in enumerate(p.slides, 1):
        if s["n"] != str(i):
            reasons.append(f"слайд {i}: data-slide=\"{s['n']}\", нужно \"{i}\"")
        if i == 1 and s["h1"] != 1:
            reasons.append("слайд 1: нужен ровно один <h1>")
        if i > 1 and s["h2"] < 1:
            reasons.append(f"слайд {i}: нет <h2>")
    if p.h1_total != 1:
        reasons.append(f"<h1> в документе: {p.h1_total}, нужен 1 (на слайде 1)")
    reasons.extend(dict.fromkeys(p.problems))
    return reasons


def main(argv):
    if len(argv) != 2:
        print("FAIL использование: check_html_form.py <папка|index.html>")
        return 1
    reasons = check(argv[1])
    if reasons:
        print("FAIL " + "; ".join(reasons))
        return 1
    print(f"PASS {argv[1]}: index.html, {SLIDES} слайдов, без внешних ресурсов")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
