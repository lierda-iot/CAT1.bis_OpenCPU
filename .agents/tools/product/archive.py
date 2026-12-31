#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Keep one durable archive page per delivered app, plus the index of them.

What it is for
    The status card (`out/statuscard/`) answers "where were we" for the next few
    days. It is written per session and is not something to read a year later.
    This tool is the other half: one page per app under `docs/product/apps/<slug>/`
    that says what the app was meant to do, how it was built, how it was proven,
    which branch/tag carries it, and what it still cannot do.

    The single source of truth is each app's own metadata block. The index table
    in `docs/product/apps/README.md` is *derived* from those blocks, so a
    hand-edited row cannot survive: `--check` re-derives the table and compares.

Metadata lives in an HTML comment so it does not render:

    <!-- meta
    slug: progress-bar
    date: 2026-11-24
    branch: feature/progress-bar
    tag: -
    acceptance: out/acceptance/20261124-094711.md
    shot: shot.jpg
    -->

Usage
    python .agents/tools/product/archive.py --new --slug progress-bar --title "实验进度页"
    python .agents/tools/product/archive.py --index
    python .agents/tools/product/archive.py --check
    python .agents/tools/product/archive.py --check --json

Exit codes
    0  index and archives agree, every cross-reference resolves
    1  something drifted (missing page, bad metadata, missing target)
    2  usage / I/O problem
    3  --new refused because the slug already exists
"""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
APPS = ROOT / "docs" / "product" / "apps"
INDEX = APPS / "README.md"
META_BEGIN = "<!-- meta"
META_END = "-->"
INDEX_BEGIN = "<!-- index:begin -->"
INDEX_END = "<!-- index:end -->"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SECTIONS = ("一句话需求", "怎么做的", "怎么证明它是对的", "分支与版本", "已知限制", "下一步")
SHOT_LIMIT = 2 * 1024 * 1024

TEMPLATE_PATH = APPS / "_TEMPLATE" / "README.md"


INDEX_HEAD = """# 作品档案

> 交付过的应用，一条一行。这张表由每个应用的 `<!-- meta -->` 块派生，
> 手改会被 `python .agents/tools/product/archive.py --check` 判红；要改就改应用自己那页。

<!-- index:begin -->
<!-- index:end -->

新增：`python .agents/tools/product/archive.py --new --slug <英文短名> --title "中文名"`
"""


class ArchiveError(Exception):
    pass


def _rel(path):
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def parse_meta(text, where="archive"):
    """Return the metadata dict of one archive page."""
    if META_BEGIN not in text:
        raise ArchiveError("%s：没有 meta 块（%s ... %s）" % (where, META_BEGIN, META_END))
    block = text.split(META_BEGIN, 1)[1].split(META_END, 1)[0]
    meta = {}
    for line in block.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip()
    return meta


def read_meta(path):
    return parse_meta(path.read_text(encoding="utf-8"), _rel(path))


def template_text():
    """The single template every new archive page starts from."""
    try:
        return TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError:
        raise ArchiveError("缺少模板：%s" % _rel(TEMPLATE_PATH))


def app_pages():
    """[(slug_dir_name, path, meta, text)] for every app directory."""
    pages = []
    if not APPS.is_dir():
        return pages
    for entry in sorted(APPS.iterdir()):
        if not entry.is_dir() or entry.name.startswith("_"):
            continue
        page = entry / "README.md"
        if not page.is_file():
            pages.append((entry.name, page, None, ""))
            continue
        text = page.read_text(encoding="utf-8")
        try:
            meta = parse_meta(text, _rel(page))
        except ArchiveError:
            meta = None
        pages.append((entry.name, page, meta, text))
    return pages


def _current_branch():
    try:
        proc = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                              cwd=str(ROOT), capture_output=True, text=True)
    except OSError:
        return None
    name = proc.stdout.strip()
    return name if proc.returncode == 0 and name and name != "HEAD" else None


def _git_exists(kind, name):
    ref = "refs/heads/%s" % name if kind == "branch" else "refs/tags/%s" % name
    try:
        proc = subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref],
                              cwd=str(ROOT), capture_output=True, text=True)
    except OSError:
        return None
    return proc.returncode == 0


def render_index(pages):
    rows = ["| 应用 | 日期 | 分支 | tag | 验收 |", "| --- | --- | --- | --- | --- |"]
    for slug, _page, meta, _text in pages:
        if not meta:
            continue
        branch = meta.get("branch", "-") or "-"
        tag = meta.get("tag", "-") or "-"
        acceptance = meta.get("acceptance", "-") or "-"
        link = "[%s](%s/README.md)" % (meta.get("title") or slug, slug)
        rows.append("| %s | %s | %s | %s | %s |"
                    % (link, meta.get("date", "-"), branch, tag, acceptance))
    return "\n".join(rows) + "\n"


def _index_block(text):
    if INDEX_BEGIN not in text or INDEX_END not in text:
        raise ArchiveError("索引里找不到 %s / %s" % (INDEX_BEGIN, INDEX_END))
    return text.split(INDEX_BEGIN, 1)[1].split(INDEX_END, 1)[0]


def update_index(pages):
    if not INDEX.is_file():
        INDEX.parent.mkdir(parents=True, exist_ok=True)
        INDEX.write_text(INDEX_HEAD, encoding="utf-8")
    text = INDEX.read_text(encoding="utf-8")
    head, rest = text.split(INDEX_BEGIN, 1)
    _old, tail = rest.split(INDEX_END, 1)
    new = head + INDEX_BEGIN + "\n" + render_index(pages) + INDEX_END + tail
    if new != text:
        INDEX.write_text(new, encoding="utf-8")
        changed = True
    else:
        changed = False
    return changed


def check(json_out=False):
    items = []
    pages = app_pages()
    if not pages:
        items.append(("档案", "FAIL", "docs/product/apps/ 下没有任何应用目录"))
        return {"ok": False, "items": items, "apps": 0}

    for slug, page, meta, text in pages:
        if meta is None:
            items.append((slug, "FAIL", "没有 README.md 或 meta 块解析失败：%s" % _rel(page)))
            continue
        problems = []
        if meta.get("slug") != slug:
            problems.append("meta.slug=%r 与目录名不一致" % meta.get("slug"))
        if not SLUG_RE.match(slug):
            problems.append("目录名只能是 a-z0-9-")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", meta.get("date", "")):
            problems.append("date 要写成 YYYY-MM-DD")
        missing = [name for name in SECTIONS if ("## " + name) not in text]
        if missing:
            problems.append("缺小节：%s" % " / ".join(missing))

        acceptance = meta.get("acceptance", "-")
        if acceptance and acceptance != "-" and not (ROOT / acceptance).is_file():
            problems.append("验收单不在了：%s" % acceptance)

        shot = meta.get("shot", "-")
        if shot and shot != "-":
            shot_path = page.parent / shot
            if not shot_path.is_file():
                problems.append("屏图不在了：%s" % _rel(shot_path))
            elif shot_path.stat().st_size > SHOT_LIMIT:
                problems.append("屏图超过 2 MB：%s" % _rel(shot_path))

        for kind in ("branch", "tag"):
            value = meta.get(kind, "-")
            if value and value != "-":
                exists = _git_exists(kind, value)
                if exists is None:
                    items.append((slug, "WARN", "没有 git，跳过 %s 校验" % kind))
                elif not exists:
                    problems.append("%s 不存在：%s" % (kind, value))

        if problems:
            items.append((slug, "FAIL", "；".join(problems)))
        else:
            items.append((slug, "PASS", "%s（%s）" % (meta.get("title") or slug, meta.get("date"))))

    # The template is the thing new pages are copied from, so it is checked like
    # one: six sections and a metadata block, or every future archive is born broken.
    try:
        template = template_text()
    except ArchiveError as exc:
        items.append(("模板", "FAIL", str(exc)))
    else:
        missing = [name for name in SECTIONS if ("## " + name) not in template]
        if missing:
            items.append(("模板", "FAIL", "缺小节：%s" % " / ".join(missing)))
        elif META_BEGIN not in template:
            items.append(("模板", "FAIL", "没有 meta 块"))
        else:
            items.append(("模板", "PASS", "六节齐全"))

    if not INDEX.is_file():
        items.append(("索引", "FAIL", "没有 docs/product/apps/README.md"))
    else:
        text = INDEX.read_text(encoding="utf-8")
        try:
            actual = _index_block(text).strip()
        except ArchiveError as exc:
            items.append(("索引", "FAIL", str(exc)))
            actual = None
        if actual is not None:
            expected = render_index(pages).strip()
            if actual == expected:
                items.append(("索引", "PASS", "%d 条，与各档案的 meta 一致" % len(pages)))
            else:
                items.append(("索引", "FAIL",
                              "索引与档案不一致；跑 `python .agents/tools/product/archive.py --index` 重生成"))

    fails = [i for i in items if i[1] == "FAIL"]
    return {"ok": not fails, "items": items, "apps": len(pages)}


def new(slug, title, date=None):
    if not SLUG_RE.match(slug or ""):
        raise ArchiveError("slug 只能用小写字母、数字、连字符：%r" % slug)
    target = APPS / slug
    if target.exists():
        print("已存在，不覆盖：%s" % _rel(target / "README.md"), file=sys.stderr)
        return 3
    target.mkdir(parents=True, exist_ok=True)
    stamp = date or datetime.date.today().isoformat()
    body = template_text()
    branch = _current_branch() or "-"
    for key, value in (("{title}", title), ("{slug}", slug), ("{date}", stamp),
                       ("{branch}", branch)):
        body = body.replace(key, value)
    (target / "README.md").write_text(body, encoding="utf-8")
    update_index(app_pages())
    print("已建档案：%s" % _rel(target / "README.md"))
    print("下一步：填六节，屏图放进同目录并写进 meta 的 shot，然后跑 --check")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="作品档案：生成 / 重建索引 / 校验")
    parser.add_argument("--new", action="store_true", help="新建一个应用档案")
    parser.add_argument("--slug", help="英文短名（小写、连字符）")
    parser.add_argument("--title", default="未命名应用")
    parser.add_argument("--date", help="覆盖日期（默认今天）")
    parser.add_argument("--index", action="store_true", help="按各档案 meta 重生成索引表")
    parser.add_argument("--check", action="store_true", help="校验档案与索引一致")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.new:
            return new(args.slug, args.title, args.date)
        if args.index:
            changed = update_index(app_pages())
            print("索引已%s：%s" % ("更新" if changed else "是最新的", _rel(INDEX)))
            return 0
        report = check()
    except ArchiveError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for where, status, detail in report["items"]:
            print("[%s] %-14s %s" % (status if status == "FAIL" else ("WARN" if status == "WARN" else "OK  "),
                                     where, detail))
        print("--")
        print("结果：%s（%d 个应用）" % ("PASS" if report["ok"] else "FAIL", report["apps"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
