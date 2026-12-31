#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Give every app its own worktree without letting the user touch git.

What it is for
    One branch is enough while you do one thing at a time. The moment two
    things must move together - the board is busy verifying A while you edit B,
    or an eight minute full build must not block a 22 second iteration - a
    second working directory is the only honest answer. This tool makes that one
    command for someone who does not know what a worktree is.

What it does, and the two rules it exists to enforce
    * `new`   - create `feature/<slug>` plus `<root>/<slug>`, then point that
                tree's `tools/toolchain/gcc` at the main checkout's toolchain
                with a directory junction. The toolchain is gitignored (only the
                four archive parts are tracked), so without the junction every
                tree would unpack 0.87 GB on its first build - 57.5 s measured.
    * `list`  - print where you are, what each tree costs, and whether its
                toolchain link and compiler are still alive.
    * `switch`- change branch inside the current tree and then rebuild with
                `all`, never `build`. Any `-D` switch change is invisible to
                make: a `build` after flipping one reports 0 CC and exit 0 with
                stale objects (measured 2026-11-24). Forcing `all` is how the
                tool remembers that so the user does not have to.
    * `sync`  - replay this branch's own commits on top of the baseline, so an
                app does not drift away from an SDK that keeps moving. Conflicts
                are never resolved automatically: the tool names the files and
                the two commands, then stops.
    * `done`  - unlink the junction first, then remove the worktree, then assert
                the main checkout's compiler still exists. A recursive delete
                that walks through the junction wipes the real toolchain; that
                happened once (2026-11-24, 6 412 files gone, 57.5 s to restore).

Usage
    python .agents/tools/product/workspace.py new progress-bar
    python .agents/tools/product/workspace.py list
    python .agents/tools/product/workspace.py switch feature/other --mode app
    python .agents/tools/product/workspace.py sync --base origin/master --dry-run
    python .agents/tools/product/workspace.py done progress-bar
    python .agents/tools/product/workspace.py list --json

Exit codes
    0  done
    2  usage problem, or the target directory / worktree is not there
    3  the tree has uncommitted changes (new / done refuse to lose work)
    4  the toolchain junction could not be created
    5  a worktree with that name is already registered
    6  after cleanup the main checkout's compiler is gone (recovery printed)
    7  sync stopped on a conflict (files and the two next commands printed)
    8  sync could not find a baseline branch
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
TOOLCHAIN = ROOT / "tools" / "toolchain" / "gcc"
COMPILER = TOOLCHAIN / "bin" / "arm-none-eabi-gcc.exe"
CONTEXT = ROOT / "docs" / "AI_CONTEXT.json"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
DONE = "done"
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


class WsError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


# --- seams the tests replace -------------------------------------------------

def git(args, cwd=None):
    """Run git and return (exit code, stdout stripped)."""
    try:
        proc = subprocess.run(["git"] + list(args), cwd=str(cwd or ROOT),
                              capture_output=True, text=True)
    except OSError as exc:
        return 127, str(exc)
    return proc.returncode, (proc.stdout or "").strip()


def run(argv):
    """Run a shell command; returns (exit code, combined output tail)."""
    proc = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, out.splitlines()[-1] if out else ""


def is_reparse(path):
    """True for junctions / symlinks - never walk into these."""
    try:
        stat = os.stat(str(path), follow_symlinks=False)
        return bool(getattr(stat, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def main_root():
    """Where worktrees live: a short path on the same drive as the checkout.

    A long path is not cosmetic here: an 85 character checkout already breaks
    gcc dependency paths (measured 2026-11-19), so trees go to `<drive>:\\w`.
    """
    override = os.environ.get("LSDK_WORKTREE_ROOT")
    if override:
        return Path(override)
    drive = Path(ROOT).drive or "C:"
    return Path(drive + os.sep) / "w"


def tree_size(path):
    """Bytes under `path`.

    Skips `.git` (shared by every worktree, so counting it would make the main
    checkout look 7.9 GB heavier than a tree that is only a directory) and skips
    reparse points (a junction is a link, not a second copy).
    """
    total = 0
    for dirpath, dirnames, filenames in os.walk(str(path)):
        for name in list(dirnames):
            if name == ".git" or is_reparse(os.path.join(dirpath, name)):
                dirnames.remove(name)
        for name in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


def worktrees():
    """[(path, branch)] from `git worktree list --porcelain`."""
    code, out = git(["worktree", "list", "--porcelain"])
    if code != 0:
        return []
    entries, current = [], {}
    for line in out.splitlines():
        if line.startswith("worktree "):
            if current:
                entries.append(current)
            current = {"path": line[len("worktree "):].strip(), "branch": ""}
        elif line.startswith("branch "):
            current["branch"] = line[len("branch "):].strip().replace("refs/heads/", "")
    if current:
        entries.append(current)
    return [(Path(e["path"]), e["branch"]) for e in entries]


def status_clean(path):
    """True when git reports no pending changes in that tree."""
    code, out = git(["status", "--porcelain"], cwd=path)
    return code == 0 and not out.strip()


def branch_exists(name):
    code, _ = git(["rev-parse", "--verify", "--quiet", "refs/heads/%s" % name])
    return code == 0


def link_toolchain(tree):
    """Point the tree's gitignored gcc dir at the main checkout's copy."""
    target = Path(tree) / "tools" / "toolchain" / "gcc"
    if target.exists() or is_reparse(target):
        return True, "already linked"
    code, out = run(["cmd", "/c", "mklink", "/J", str(target), str(TOOLCHAIN)])
    if code != 0 or not COMPILER.exists():
        raise WsError("工具链联接失败（mklink /J）：%s\n手工修：cmd /c mklink /J \"%s\" \"%s\""
                      % (out or "未知原因", target, TOOLCHAIN), code=4)
    return True, "linked"


def unlink_toolchain(tree):
    """Remove the junction itself, never the directory it points at."""
    target = Path(tree) / "tools" / "toolchain" / "gcc"
    if not is_reparse(target):
        return False
    code, out = run(["cmd", "/c", "rmdir", str(target)])
    if code != 0:
        raise WsError("摘联接失败（rmdir，不带 /s）：%s；不要用 Remove-Item -Recurse 硬删" % out, code=4)
    return True


def assert_compiler():
    if COMPILER.is_file():
        return
    raise WsError(
        "主检出的编译器不见了：%s\n"
        "恢复：在仓库根跑一次 `build.bat check PROJECT=<工程> MODEM=<丝印> MODEMPKG=<底包>`，"
        "它会懒解压约 57.5 秒。" % COMPILER, code=6)


def board_defaults():
    """(project, modem, modem_pkg) from the machine-readable board block."""
    try:
        data = json.loads(CONTEXT.read_text(encoding="utf-8"))
        ident = data["always_inject"]["board"]["identity"]
        return (ident["project"], ident["modem"], ident["modem_pkg"])
    except (OSError, ValueError, KeyError):
        raise WsError("读不到 %s 里的 board.identity；请显式给 --project/--modem/--pkg"
                      % CONTEXT.relative_to(ROOT))


# --- actions -----------------------------------------------------------------

def cmd_new(args):
    if not SLUG_RE.match(args.slug or ""):
        raise WsError("名字只能用小写字母、数字、连字符，且不超过 31 个字符：%r" % args.slug)
    root = Path(args.root) if args.root else main_root()
    target = root / args.slug
    for path, _branch in worktrees():
        if path.resolve() == target.resolve():
            raise WsError("已有同名工作树：%s（先跑 list 看看）" % path, code=5)
    if target.exists():
        raise WsError("目录已存在，不覆盖：%s" % target)

    if not status_clean(ROOT):
        raise WsError("主检出还有没提交的改动，先处置再开新树：\n"
                      "  git stash push -u -m wip      # 暂存\n"
                      "  git status --short            # 或先提交", code=3)

    branch = "feature/%s" % args.slug
    root.mkdir(parents=True, exist_ok=True)
    if branch_exists(branch):
        code, out = git(["worktree", "add", str(target), branch])
        reuse = True
    else:
        code, out = git(["worktree", "add", "-b", branch, str(target)])
        reuse = False
    if code != 0:
        raise WsError("git worktree add 失败：%s" % out)

    linked, note = link_toolchain(target)
    project, modem, pkg = board_defaults()
    print("已建工作树：%s" % target)
    print("  分支：%s%s" % (branch, "（复用已有分支）" if reuse else ""))
    print("  工具链：%s" % ("已联接到主检出（0 增量磁盘）" if linked else note))
    print("下一步：")
    print("  cd %s" % target)
    print("  .\\build.bat all PROJECT=%s MODEM=%s MODEMPKG=%s BUILD_MODE=demo"
          % (project, modem, pkg))
    print("  烧录前先排队：同一块板同一时间只能刷一个。")
    return 0


def cmd_list(args):
    rows = []
    here = Path.cwd().resolve()
    for path, branch in worktrees():
        try:
            here_in = str(here).lower().startswith(str(path.resolve()).lower())
        except OSError:
            here_in = False
        size = tree_size(path)
        gcc = path / "tools" / "toolchain" / "gcc"
        linked = is_reparse(gcc)
        rows.append({
            "now": here_in,
            "path": str(path),
            "branch": branch,
            "mb": round(size / (1024 * 1024), 1),
            "toolchain": "junction" if linked else ("own copy" if gcc.is_dir() else "missing"),
        })
    if args.json:
        print(json.dumps({"root": str(main_root()), "worktrees": rows}, ensure_ascii=False, indent=2))
        return 0
    print("你现在在这里 → %s" % here)
    print("%-4s %-44s %-34s %8s %s" % ("", "目录", "分支", "占用", "工具链"))
    for row in rows:
        print("%-4s %-44s %-34s %7.1fG %s"
              % ("*" if row["now"] else "", row["path"], row["branch"] or "(detached)",
                 row["mb"] / 1024, row["toolchain"]))
    print("--")
    print("新建根：%s（可用 LSDK_WORKTREE_ROOT 改）｜编译器：%s"
          % (main_root(), "在" if COMPILER.is_file() else "不在"))
    return 0


def cmd_switch(args):
    code, out = git(["switch", args.branch])
    if code != 0:
        raise WsError("切分支失败：%s" % out)
    print("已切到：%s" % args.branch)
    if args.no_build:
        print("按 --no-build 跳过重编；提醒：开关变了必须 all，否则会拿到旧固件。")
        return 0

    project = args.project
    modem = args.modem
    pkg = args.pkg
    if not (project and modem and pkg):
        d_project, d_modem, d_pkg = board_defaults()
        project = project or d_project
        modem = modem or d_modem
        pkg = pkg or d_pkg
    print("开关可能变了，这次走 all（全量，约 8 分钟），不等增量：")
    argv = ["cmd", "/c", ".\\build.bat", "all",
            "PROJECT=%s" % project, "MODEM=%s" % modem, "MODEMPKG=%s" % pkg,
            "BUILD_MODE=%s" % args.mode]
    for extra in args.switch or []:
        argv.append(extra)
    print("  " + " ".join(argv[2:]))
    code, tail = run(argv)
    if code != 0:
        raise WsError("全量编译失败（exit %d）：%s" % (code, tail))
    print("全量编译完成：%s" % (tail or "ok"))
    return 0


BASE_CANDIDATES = ("main", "master", "origin/main", "origin/master")


def resolve_base(override=None):
    """Pick the baseline ref: explicit > env > main/master > origin/HEAD."""
    for ref in (override, os.environ.get("LSDK_BASELINE")):
        if ref:
            code, _ = git(["rev-parse", "--verify", "--quiet", ref + "^{commit}"])
            if code == 0:
                return ref
            raise WsError("基线不存在：%s" % ref, code=8)
    for ref in BASE_CANDIDATES:
        code, _ = git(["rev-parse", "--verify", "--quiet", ref + "^{commit}"])
        if code == 0:
            return ref
    raise WsError("找不到基线分支（试过 %s）；用 --base 指定，或设 LSDK_BASELINE"
                  % " / ".join(BASE_CANDIDATES), code=8)


def cmd_sync(args):
    if not status_clean(Path.cwd()):
        raise WsError("这个树有没提交的改动，先提交或 stash 再同步", code=3)
    base = resolve_base(args.base)
    code, ahead = git(["rev-list", "--count", "%s..HEAD" % base])
    if code != 0:
        raise WsError("算不出领先提交数：%s" % ahead)
    count = ahead.strip() or "0"
    if count == "0":
        print("已经和 %s 齐平，没有要重放的提交。" % base)
        return 0
    print("基线：%s；本分支自己的提交：%s 个" % (base, count))
    code, listing = git(["log", "--oneline", "--no-decorate", "%s..HEAD" % base])
    for line in listing.splitlines():
        print("  " + line)

    if args.dry_run:
        code, files = git(["diff", "--name-only", "%s...HEAD" % base])
        touched = len([x for x in files.splitlines() if x.strip()])
        print("--dry-run：会把这 %s 个提交接到 %s 上，涉及 %d 个文件；没有动手。" % (count, base, touched))
        return 0

    code, out = git(["rebase", base])
    if code != 0:
        _code, conflicted = git(["diff", "--name-only", "--diff-filter=U"])
        files = [x for x in conflicted.splitlines() if x.strip()]
        print("同步停在冲突上（改动一概没丢）：")
        for name in files:
            print("  冲突文件：%s" % name)
        print("两条出路：")
        print("  1) 改完这些文件后：git add <文件> && git rebase --continue")
        print("  2) 什么都不想动：git rebase --abort（回到同步前）")
        raise WsError("sync 需要人来决定怎么合，工具不替你选", code=7)
    print("已把 %s 个提交接到 %s 上；下一步跑一次全量构建确认没退化。" % (count, base))
    return 0


def cmd_done(args):
    root = Path(args.root) if args.root else main_root()
    target = root / args.slug if args.slug else Path.cwd()
    entries = {path.resolve(): branch for path, branch in worktrees()}
    if target.resolve() not in entries:
        raise WsError("没有登记这个工作树：%s（list 看看）" % target)
    if target.resolve() == ROOT.resolve():
        raise WsError("这是主检出，不能删；done 只删工作树")

    if not status_clean(target):
        raise WsError("这个树还有没提交的改动，先提交或 stash 再收工：%s" % target, code=3)

    unlinked = unlink_toolchain(target)
    code, out = git(["worktree", "remove", "--force", str(target)])
    if code != 0:
        raise WsError("git worktree remove 失败：%s" % out)
    assert_compiler()
    branch = entries[target.resolve()]
    print("已删除工作树：%s%s" % (target, "（先摘了工具链联接）" if unlinked else ""))
    print("分支保留：%s" % branch)
    print("要发布就打 tag：git tag -a v1.0.0-%s -m \"...\"" % args.slug)
    print("主检出工具链：在（未受影响）")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="给每个应用一个工作树（用户不用碰 git）")
    sub = parser.add_subparsers(dest="action")

    p_new = sub.add_parser("new", help="新建 feature 分支 + 工作树 + 工具链联接")
    p_new.add_argument("slug")
    p_new.add_argument("--root", help="工作树根目录（默认 <盘符>:\\w）")

    p_list = sub.add_parser("list", help="列出所有工作树：在哪、多大、工具链是否在")
    p_list.add_argument("--json", action="store_true")

    p_switch = sub.add_parser("switch", help="切分支并强制全量重编")
    p_switch.add_argument("branch")
    p_switch.add_argument("--project")
    p_switch.add_argument("--modem")
    p_switch.add_argument("--pkg")
    p_switch.add_argument("--mode", default="demo", choices=("demo", "app"))
    p_switch.add_argument("--switch", action="append", help="额外的 -D 开关，如 HWDEMO_X_EN=y")
    p_switch.add_argument("--no-build", action="store_true", help="只切分支，不重编")

    p_sync = sub.add_parser("sync", help="把分支自己的提交接到基线上（冲突不自动解决）")
    p_sync.add_argument("--base", help="基线 ref（默认 main/master/origin/master）")
    p_sync.add_argument("--dry-run", action="store_true", help="只看会重放哪些提交")

    p_done = sub.add_parser("done", help="收工：摘联接、删工作树、保留分支")
    p_done.add_argument("slug", nargs="?")
    p_done.add_argument("--root")

    args = parser.parse_args(argv)
    if not args.action:
        parser.print_help()
        return 2
    try:
        return {"new": cmd_new, "list": cmd_list, "switch": cmd_switch,
                "sync": cmd_sync, "done": cmd_done}[args.action](args)
    except WsError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
