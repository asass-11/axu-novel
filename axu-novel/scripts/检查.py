# -*- coding: utf-8 -*-
"""阿序AI 长篇小说工作流 7.0 只读辅助检查脚本。

用途：
1. 单章检查：初稿写完后查几件机械的事——字数和目标差多少、有没有漏删的流程标记和加粗、有没有原样照抄细纲或处境卡、章内哪些词组重复了好几次、常读的档案有没有超重。
2. 结构总览（看）：把一段已写正文每章的字数、分场和头尾摆成一张表，一眼看出是不是章章一个样。

不查写得好不好：用词、情绪、句子松紧归写后自检（references/去AI味.md）和读者，脚本里不放词表，也不数连接词。
说明：不打分，不设及格线，不修改任何文件。
用法：
  python -I -B -X utf8 检查.py <初稿或候选正文.md> [04-大纲.md]
  python -I -B -X utf8 检查.py 看 <项目目录> [起章] [止章]
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

# 两个工具独立运行，隔离模式下不导入项目或工作目录里的模块。
import os
import stat


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def local(path):
    """仅整理本地路径的写法，不跟随文件系统链接。"""
    p = Path(path)
    raw = str(path)
    need(raw and not raw.startswith(("//", "\\\\")) and ".." not in p.parts,
         "只接受本地路径，不使用上级目录、网络路径或设备路径")
    if os.name == "nt":
        need(not p.anchor or (p.is_absolute() and re.fullmatch("[A-Za-z]:", p.drive)),
             "请使用本地绝对路径或普通相对路径")
    if not p.is_absolute():
        p = Path.cwd() / p
    need(not p.anchor.startswith(("//", "\\\\")), "请在本机目录运行")
    for part in p.parts[1:]:
        need(":" not in part and not part.endswith((" ", ".")) and
             all(c.isprintable() for c in part) and
             not re.fullmatch(r"(?i:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])",
                              part.partition(".")[0].rstrip()), "路径中有特殊名称")
    return p


def plain(path, directory=False):
    """逐段检查，先核父目录，再接触子项。只处理真实目录和普通单链接文件。"""
    p = local(path)
    for part in (*reversed(p.parents), p):
        info = part.lstat()
        need(not stat.S_ISLNK(info.st_mode) and
             not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024),
             "不读取链接或重解析点，请直接使用本地普通文件")
        if part != p or directory:
            need(stat.S_ISDIR(info.st_mode), "项目目录无效")
        else:
            need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "请使用普通原件，不读取硬链接或设备")
            need(info.st_size <= 2 * 1024 * 1024, "单个文件超过 2 MiB，请手动核对")
    return p


def exists_file(path):
    try:
        plain(path)
    except FileNotFoundError:
        return False
    return True


def read(path, limit=2 * 1024 * 1024):
    with plain(path).open("rb") as stream:
        data = stream.read(limit + 1)
    need(len(data) <= limit, "超出本次读取上限，请缩小范围或手动核对")
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    need(not re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f]", text), "文件含异常控制字符")
    return text


def project(path):
    root = plain(path, directory=True)
    plain(root / "01-项目状态.md")
    return root


def approved(root, limit=None):
    state = read(root / "01-项目状态.md")
    parts = re.split(r"(?m)^##[ \t]+", state)
    current = "\n".join(p for p in parts if p.startswith(("正文进度", "现在在哪", "正式事实边界"))) or state
    fields = re.findall(r"(?m)^[ \t*-]*(?:已采用到|正式到)[ ：:]*([^\n]*)", current)
    nums = [re.match(r"第?\s*([0-9]{1,7})(?:章|\s|$|[，,。；（(])", f) for f in fields]
    need(nums and all(nums), "项目状态缺少明确的已采用章号，请先核实或手动查")
    numbers = {int(n[1]) for n in nums}
    need(len(numbers) == 1 and (limit is None or numbers == {limit}), "已采用范围与项目状态不一致")
    return numbers.pop()


def chapters(root, start, stop):
    need(1 <= start <= stop <= 9999999, "起止章号无效")
    items = {}
    for path in plain(root / "正文", directory=True).iterdir():
        match = re.fullmatch(r"第([0-9]{1,7})章\.md", path.name)
        if match:
            n = int(match[1])
            if start <= n <= stop:
                need(n not in items, f"第{n}章有重号，请核对采用版本")
                items[n] = plain(path)
    need(len(items) == stop - start + 1, "范围内缺章或文件名不符合 第NNN章.md，请手动核实")
    return dict(sorted(items.items()))


def check_chapter(n, lines):
    title = re.match(r"^#*\s*第([0-9]+)章", lines[0]) if lines else None
    need(title and int(title[1]) == n, f"第{n}章题头与章号不符，请核原稿")
    need(not any(re.match(r"^\s*#{0,6}\s*第[0-9]+章(?:\s|$|[:：])", s) for s in lines[1:]),
         f"第{n}章疑似混有其他章节，请核原件")

汉字正则 = re.compile(r"[\u4e00-\u9fff]")
标题行正则 = re.compile(r"^\s*(?:#+\s*.*|第\s*[一二三四五六七八九十百千零\d]+\s*[章节回].*)$")
分场正则 = re.compile(r"^\s*(?:…+|\.{3,}|\*(?:\s*\*){2,}|[-—－]{2,}|[※◇◆☆★·]+)\s*$")
章题正则 = re.compile(r"^\s*#*\s*第\s*([一二三四五六七八九十百千零〇两\d]+)\s*[章节回]\s*(.*)$")

流程脏标记 = [
    "处境卡", "【开写前】", "【正文】", "【写完对一下】",
    "采用核对", "伏笔回收", "作者备注", "v1-初稿", "v2-候选",
]


def 读文本(路径: Path) -> str:
    return read(路径)


def 数汉字(文本: str) -> int:
    return len(汉字正则.findall(文本))


def 数含标点(文本: str) -> int:
    return len(re.sub(r"\s", "", 文本))


def 解析本书规则(规则路径: Path) -> tuple[int, int] | None:
    """返回本书的目标字数上下限；没填或读不到返回 None。"""
    if not exists_file(规则路径):
        return None
    内容 = 读文本(规则路径)
    for 行 in 内容.splitlines():
        if "字数" in 行 or ("每章" in 行 and "字" in 行):
            清理行 = re.sub(r"[（(][^）)]*[）)]", "", 行)
            if "待填写" in 清理行:
                continue
            区间匹配 = re.search(r"(\d{3,5})[ \t]*(?:[-—~～至到])[ \t]*(\d{3,5})", 清理行)
            单值匹配 = re.search(r"(\d{3,5})\s*字?", 清理行.split("：")[-1].split(":")[-1])
            if 区间匹配:
                a, b = int(区间匹配.group(1)), int(区间匹配.group(2))
                return (min(a, b), max(a, b))
            if 单值匹配:
                v = int(单值匹配.group(1))
                return (int(v * 0.85), int(v * 1.15))
    return None


def 连续重合(正文: str, 参照: str, 窗口: int = 12) -> list[str]:
    正 = "".join(汉字正则.findall(正文))
    参 = "".join(汉字正则.findall(参照))
    if len(正) < 窗口 or len(参) < 窗口:
        return []
    正集合 = {正[i:i + 窗口] for i in range(len(正) - 窗口 + 1)}
    命中, i = [], 0
    while i <= len(参) - 窗口:
        if 参[i:i + 窗口] in 正集合:
            j = i + 窗口
            # 限制展示片段长度，避免长篇重复时逐字试到整章。
            while j < min(len(参), i + 80) and 参[i:j + 1] in 正:
                j += 1
            片段 = 参[i:j]
            if 片段 not in 命中:
                命中.append(片段)
                if len(命中) == 7:
                    return 命中
            i = j
        else:
            i += 1
    return 命中


def 扫描重复短语(段落列表: list[str], 最短: int = 4, 最长: int = 8, 至少: int = 3) -> list[tuple[str, int]]:
    计数: Counter[str] = Counter()
    for 小句 in re.split(r"[^\u4e00-\u9fff]+", "\n".join(段落列表)):
        for n in range(最短, 最长 + 1):
            for i in range(len(小句) - n + 1):
                计数[小句[i:i + n]] += 1
    候选 = sorted(((w, c) for w, c in 计数.items() if c >= 至少),
                key=lambda x: (-x[1], -len(x[0])))
    保留: list[tuple[str, int]] = []
    for w, c in 候选:
        if not any(w in k and c <= kc for k, kc in 保留):
            保留.append((w, c))
            if len(保留) == 18:
                break
    return sorted(保留, key=lambda x: (-x[1], -len(x[0])))


def 提取当前细纲段(大纲文本: str) -> str:
    匹配 = re.search(r"^##\s*当前细纲\b(.*)$", 大纲文本, flags=re.M | re.S)
    return 匹配.group(1) if 匹配 else 大纲文本


def 体检项目档案(项目根: Path) -> list[str]:
    提示: list[str] = []
    警戒表 = [
        ("00-写作规则.md", 8000),
        ("02-设定.md", 15000),
        ("03-人物.md", 15000),
        ("04-大纲.md", 18000),
        ("记录-人物现状.md", 9000),
        ("记录-资源.md", 6000),
    ]
    尺寸摘要 = []
    for 文件名, 上限 in 警戒表:
        p = 项目根 / 文件名
        if exists_file(p):
            内容 = 读文本(p)
            长度 = len(内容)
            尺寸摘要.append(f"{文件名}={长度}字")
            if 长度 > 上限:
                提示.append(f"超重提醒：{文件名} 已达 {长度} 字符（建议控制在 {上限} 以内，检查是否漏做归档或塞入了过程账）。")
            if 文件名 in ("记录-人物现状.md", "记录-资源.md"):
                更新节 = re.findall(r"第\s*[一二三四五六七八九十百零\d]+\s*章更新", 内容)
                if len(更新节) >= 2:
                    提示.append(f"堆积警告：{文件名} 出现 {len(更新节)} 处“第N章更新”，违反原地更新规矩，请合并为当前状态。")
            if 文件名 == "02-设定.md" and "采用核对" in 内容:
                提示.append("堆积警告：02-设定.md 含有“采用核对”记录，设定档不应存每章核对流水。")
            if 文件名 == "04-大纲.md":
                细纲段 = 提取当前细纲段(内容)
                细纲章数 = len(re.findall(r"^#{2,4}\s*第\s*[一二三四五六七八九十百零\d]+\s*章", 细纲段, flags=re.M))
                if 细纲章数 > 12:
                    提示.append(f"堆积警告：04-大纲.md 的当前细纲积压了 {细纲章数} 章，检查已采用章节是否忘了移入 记录-归档/。")
    if 尺寸摘要:
        提示.insert(0, "档案体积：" + "，".join(尺寸摘要))
    return 提示


def 拆章(全文: str) -> tuple[str, list[str]]:
    """返回章题和正文各行；文末给作者看的“待确认事项”不算正文。"""
    正文 = re.split(r"\n#+\s*待确认事项\b|\n\*\*待确认事项\*\*", 全文.replace("\r\n", "\n"), maxsplit=1)[0]
    行 = 正文.strip().split("\n")
    return (行[0].strip(), 行[1:]) if 行 else ("", [])


def 分场(行: list[str]) -> list[str]:
    场, 手上 = [], []
    for 一行 in 行 + ["……"]:
        if 分场正则.match(一行):
            if "".join(手上).strip():
                场.append("\n".join(手上).strip())
            手上 = []
        else:
            手上.append(一行)
    return 场


def 截(文: str, 长: int, 从尾: bool = False) -> str:
    文 = 文.strip()
    if len(文) <= 长:
        return 文
    return "…" + 文[-长:] if 从尾 else 文[:长] + "…"


def 末段(行: list[str]) -> str:
    return next((一行.strip() for 一行 in reversed(行) if 一行.strip()), "")


def 看结构(项目目录: str, 起: int | None = None, 止: int | None = None) -> None:
    根 = project(项目目录)
    已采用 = approved(根)
    终点 = 已采用 if 止 is None else 止
    need(终点 <= 已采用, "止章超过已采用范围")
    全 = chapters(根, 1 if 起 is None else 起, 终点)
    要 = list(全)
    场数: dict[int, int] = {}
    短尾 = 0
    for 号 in 要:
        全文 = read(全[号], 256 * 1024)
        check_chapter(号, 全文.splitlines())
        题, 行 = 拆章(全文)
        场 = 分场(行)
        长 = [数含标点(一场) for 一场 in 场]
        场数[len(场)] = 场数.get(len(场), 0) + 1
        尾 = 末段(行)
        短尾 += len(尾) <= 15
        合 = 章题正则.match(题)
        print(f"{号}　{截((合.group(2) if 合 else 题).strip(), 80)}｜{sum(长)} 字，{len(场)} 场 {'/'.join(map(str, 长))}")
        print(f"　　头：{截(场[0].splitlines()[0] if 场 else '', 30)}")
        print(f"　　尾：{截(尾, 34, True)}")
    print(
        f"\n一共 {len(要)} 章。"
        + "，".join(f"{几}场的 {次} 章" for 几, 次 in sorted(场数.items()))
        + f"。最后一段只有十五字以内的 {短尾} 章。"
    )


def 检查单章(章节文件: str, 大纲文件: str | None = None) -> None:
    章节路径 = local(章节文件)
    need(章节路径.suffix == ".md" and 章节路径.parent.name in ("正文", "待确认"),
         "请指定本书待确认或正文目录下的 Markdown 章节")
    项目根 = project(章节路径.parent.parent)
    if 大纲文件:
        need(local(大纲文件) == 项目根 / "04-大纲.md", "只比对本书 04-大纲.md")
        plain(项目根 / "04-大纲.md")
    全文 = read(章节路径, 256 * 1024)
    if 章节路径.parent.name == "正文":
        标记 = re.fullmatch(r"第([0-9]{1,7})章\.md", 章节路径.name)
        need(标记 and 1 <= int(标记[1]) <= approved(项目根), "请选择明确已采用的章节")
        号 = int(标记[1])
        need(chapters(项目根, 号, 号)[号] == 章节路径, "请核对章号")
        check_chapter(号, 全文.splitlines())
    待确认切分 = re.split(r"\n#+\s*待确认事项\b|\n\*\*待确认事项\*\*", 全文, maxsplit=1)
    正文主体 = 待确认切分[0]
    含待确认尾注 = len(待确认切分) > 1

    开头, 换行, 余下 = 正文主体.lstrip().partition("\n")
    if re.match(r"^(?:#[ \t]+|(?:#{1,6}[ \t]*)?第[ \t]*[一二三四五六七八九十百千零〇两\d]+[ \t]*[章节回](?:[ \t：:　]|$))", 开头):
        正文主体 = 余下
    行列表 = 正文主体.splitlines()
    段落 = [l.strip() for l in 行列表 if l.strip() and not 标题行正则.match(l)]

    汉字数 = 数汉字(正文主体)
    含标点数 = 数含标点(正文主体)

    目标区间 = 解析本书规则(项目根 / "00-写作规则.md") if 项目根 else None

    print(f"【字数统计】纯汉字：{汉字数} ｜ 含标点去空白：{含标点数}（不计开头明确章题、待确认附注）")
    if 目标区间:
        下限, 上限 = 目标区间
        print(f"  本书目标：{下限}—{上限} 字（含标点，读自 00-写作规则.md）")
        if 含标点数 < int(下限 * 0.75):
            print(f"  ⚠ 字数明显偏少：本书目标 {下限}—{上限} 字（含标点），当前仅 {含标点数} 字，检查重头戏是否未展开就草草收笔。")
        elif 含标点数 > int(上限 * 1.20):
            print(f"  ⚠ 字数明显超标：本书目标 {下限}—{上限} 字（含标点），当前已达 {含标点数} 字，看有没有多余的过场或重复解释；不为压字数砍重头戏，也不把随戏带出的背景挪到开头。")
    else:
        print("  没读到本书目标字数：00-写作规则.md 里找不到写着每章字数的那一行，字数只统计、不比对。")

    加粗数 = len(re.findall(r"\*\*[^*\n]+\*\*", 正文主体))
    if 加粗数 > 0:
        print("  ⚠ 正文主体带有 **加粗** 语法，发布网文通常不用加粗，请清理。")

    命中脏词 = [m for m in 流程脏标记 if m in 正文主体]
    if 命中脏词:
        print("  ⚠ 正文主体疑似漏删流程词：" + "、".join(命中脏词))
    if 含待确认尾注:
        print("  ℹ 文末附有“待确认事项”小节（确有新设定或走法差异请保留，无实质待定项请删净）。")

    重复门槛 = max(3, round(汉字数 / 1200))
    口头禅 = 扫描重复短语(段落, 至少=重复门槛)
    if 口头禅:
        print(f"【章内重复词组】（4—8字，出现≥{重复门槛}次；人名地名和正常重复不用管，只看有没有同一种说法反复用）：")
        print("  " + "、".join(f"{w}×{c}" for w, c in 口头禅[:18]))

    比对来源: list[tuple[str, Path]] = []
    if exists_file(项目根 / "04-大纲.md"):
        比对来源.append(("04-大纲(当前细纲)", 项目根 / "04-大纲.md"))

    章号匹配 = re.search(r"第(\d+)章", 章节路径.name)
    if 项目根 and 章号匹配:
        处境卡路径 = 项目根 / "待确认" / f"第{章号匹配.group(1)}章-处境卡.md"
        if exists_file(处境卡路径):
            比对来源.append((处境卡路径.name, 处境卡路径))

    if not any(名称.startswith("04-大纲") for 名称, _ in 比对来源):
        print("  ℹ 未比对细纲，未找到大纲文件。")
    if not any(名称.endswith("处境卡.md") for 名称, _ in 比对来源):
        print("  ℹ 未比对处境卡，未定位对应文件。")

    for 名称, 路径 in 比对来源:
        源文本 = 读文本(路径)
        if "04-大纲" in 名称:
            源文本 = 提取当前细纲段(源文本)
        重合列表 = 连续重合("\n".join(段落), 源文本, 窗口=12)
        if 重合列表:
            print(f"【照抄预警】与 {名称} 存在 {min(len(重合列表), 6)} 处示例，连续≥12个汉字重合（忽略标点等非汉字，约定原话和专名可能正常）：")
            for 句 in 重合列表[:6]:
                print(f"  - {句}")

    if 项目根:
        print("【长篇档案体检】")
        for 行 in 体检项目档案(项目根):
            print("  " + 行)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 2 and sys.argv[1] == "看":
        解析器 = argparse.ArgumentParser(prog="检查.py 看", description="把一段已写正文摆成结构表，看是不是章章一个样")
        解析器.add_argument("项目目录", help="小说项目根目录（内含 01-项目状态.md 和 正文/）")
        解析器.add_argument("起章", type=int, nargs="?", help="可选：起始章号")
        解析器.add_argument("止章", type=int, nargs="?", help="可选：结束章号")
        参数 = 解析器.parse_args(sys.argv[2:])
        看结构(参数.项目目录, 参数.起章, 参数.止章)
    else:
        解析器 = argparse.ArgumentParser(description="阿序AI 长篇小说工作流 7.0 只读辅助检查脚本（另支持：检查.py 看 <项目目录> [起章] [止章]）")
        解析器.add_argument("章节文件", help="初稿或候选正文路径")
        解析器.add_argument("大纲文件", nargs="?", help="可选：04-大纲.md 路径")
        参数 = 解析器.parse_args()
        检查单章(参数.章节文件, 参数.大纲文件)

if __name__ == "__main__":
    try:
        main()
    except UnicodeError:
        sys.exit("未完成，请使用 UTF-8 纯文本。")
    except OSError:
        sys.exit("未完成，请核实项目路径、普通文件与读取权限。")
    except ValueError as exc:
        sys.exit(f"未完成　{exc}")
