"""个人学习系统的命令行入口。运行代码与学习库分别存放。"""
import argparse
import shutil
import sqlite3
import sys
from pathlib import Path, PureWindowsPath

import learning
import vault_notes

SKILL = Path(__file__).resolve().parents[1]
ASSETS = SKILL / "assets"
MARKER = ".personal-learning-v1"


def subject_name(value):
    if (not value.strip() or value != value.strip() or value.endswith(".")
            or any(ord(c) < 32 or c in '<>:"/\\|?*[]#^' for c in value)
            or PureWindowsPath(value).is_reserved()):
        raise argparse.ArgumentTypeError("请用可作文件夹名称的学科名，如“线性代数”")
    return value


def copy_missing(source, target):
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        output = target.open("xb")
    except FileExistsError:
        if not target.is_file():
            raise
        return
    with output, source.open("rb") as data:
        shutil.copyfileobj(data, output)


def initialize(root, names):
    if root == SKILL or SKILL in root.parents:
        raise ValueError("请选择技能安装目录以外的学习库位置")
    root.mkdir(parents=True, exist_ok=True)
    marker = root / MARKER
    if not marker.is_file() and any(p.name != ".obsidian" or not p.is_dir() for p in root.iterdir()):
        raise ValueError("此文件夹已有其他内容，请指定新目录或空目录。在现有 Obsidian 仓库中请指定专用子目录。")
    marker.touch(exist_ok=True)
    for source in ASSETS.rglob("*"):
        if source.is_file():
            copy_missing(source, root / source.relative_to(ASSETS))
    # 学习库可以建在某个 Git 项目里，个人作答默认留在本地。
    ignore = root / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    for name in names:
        folder = root / "subjects" / name
        for area in ("教材", "作业", "试卷", "笔记", "source_exams", "question_bank",
                     "worksheets", "mock_exams", "answer_keys", "submissions", "grading"):
            (folder / area).mkdir(parents=True, exist_ok=True)
        if not learning.course_route(folder).exists():
            route = folder / f"{name}课程路线.md"
            with route.open("x", encoding="utf-8") as stream:
                stream.write(f"# {name}课程路线\n\n## 学习目标\n\n## 章节与资料\n\n"
                             "填写章节、材料位置与要独立完成的练习。\n\n"
                             "## 练习与复习\n\n[复测日期](../../REVIEW_QUEUE.md) · "
                             "[错题与错因](./错误档案.md) · "
                             "[作答与订正记录](./独立考核记录.md) · "
                             "[学习进度](./学习进度.md)\n\n[星标知识点与公式](./知识档案.md) · "
                             "[返回看板](../../DASHBOARD.md)\n")
    learning.run(root, ["refresh"])
    vault_notes.seed_bookmarks(root)
    print(root / "DASHBOARD.md")
    print(vault_notes.open_uri(root / "DASHBOARD.md"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", required=True, type=Path, help="学习库路径")
    parser.add_argument("command", choices=("init", "learn", "paper"))
    parser.add_argument("args", nargs=argparse.REMAINDER)
    opts = parser.parse_args()
    root = opts.vault.resolve()
    if opts.command == "init":
        init = argparse.ArgumentParser(description="创建空学习库，或给已有学习库添加学科")
        init.add_argument("subjects", nargs="+", type=subject_name, help="一门或多门学科")
        initialize(root, init.parse_args(opts.args).subjects)
        return
    if not (root / "settings.json").is_file() or not (root / "subjects").is_dir():
        raise ValueError("找不到学习库的 settings.json 或 subjects，请核对 --vault 或先执行 init")
    if opts.command == "learn":
        learning.run(root, opts.args)
    else:
        try:
            import papers
        except ModuleNotFoundError as error:
            if error.name not in {"pymupdf", "PIL", "matplotlib"}:
                raise
            raise ValueError("纸卷模块缺少依赖，请使用当前 Python 安装 " +
                             str(SKILL / "requirements-papers.txt")) from error
        print(papers.run(root, opts.args))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, sqlite3.Error, OSError) as error:
        sys.exit(f"学习系统：{error}")
