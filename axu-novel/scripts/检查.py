# -*- coding: utf-8 -*-
"""阿序AI 长篇小说工作流 6.0 只读辅助检查脚本。

用途：初稿写完后查几件机械的事：字数和目标差多少、有没有漏删的流程标记和加粗、有没有原样照抄细纲或处境卡、章内哪些词组重复了好几次、常读的档案有没有超重。
不查写得好不好：用词、情绪、句子松紧归写后自检（references/去AI味.md）和读者，脚本里不放词表，也不数连接词。
说明：不打分，不设及格线，不修改任何文件。
用法：python 检查.py <初稿或候选正文.md> [04-大纲.md]
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

汉字正则 = re.compile(r"[\u4e00-\u9fff]")
标题行正则 = re.compile(r"^\s*(?:#+\s*.*|第\s*[一二三四五六七八九十百千零\d]+\s*[章节回].*)$")

流程脏标记 = [
    "处境卡", "【开写前】", "【正文】", "【写完对一下】",
    "采用核对", "伏笔回收", "作者备注", "v1-初稿", "v2-候选",
]


def 读文本(路径: Path) -> str:
    """先按 UTF-8 读；作者用记事本另存成 GBK 的，退回 GB18030 读。"""
    try:
        return 路径.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return 路径.read_text(encoding="gb18030", errors="replace")


def 数汉字(文本: str) -> int:
    return len(汉字正则.findall(文本))


def 数含标点(文本: str) -> int:
    return len(re.sub(r"\s", "", 文本))


def 定位项目根(章节路径: Path) -> Path | None:
    当前 = 章节路径.resolve().parent
    for _ in range(4):
        if (当前 / "01-项目状态.md").is_file() or (当前 / "00-写作规则.md").is_file():
            return 当前
        if 当前.parent == 当前:
            break
        当前 = 当前.parent
    return None


def 解析本书规则(规则路径: Path) -> tuple[int, int] | None:
    """返回本书的目标字数上下限；没填或读不到返回 None。"""
    if not 规则路径.is_file():
        return None
    内容 = 读文本(规则路径)
    # 6.0 模板把字数写在开头；4.0、5.0 的旧模板写在文末“本书的其他要求”里，所以读全文。
    for 行 in 内容.splitlines():
        if "字数" in 行 or ("每章" in 行 and "字" in 行):
            # 括号里的都是说明或举例（比如“番茄常见 2000—2500 字”），不当成本书的目标。
            清理行 = re.sub(r"[（(][^）)]*[）)]", "", 行)
            if "待填写" in 清理行:
                continue
            区间匹配 = re.search(r"(\d{3,5})\s*(?:[-—~～至到])\s*(\d{3,5})", 清理行)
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
            while j < len(参) and 参[i:j + 1] in 正:
                j += 1
            片段 = 参[i:j]
            if 片段 not in 命中:
                命中.append(片段)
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
    候选 = sorted(((w, c) for w, c in 计数.items() if c >= 至少), key=lambda x: (-len(x[0]), -x[1]))
    保留: list[tuple[str, int]] = []
    for w, c in 候选:
        if not any(w in k and c <= kc for k, kc in 保留):
            保留.append((w, c))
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
        if p.is_file():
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


def main(章节文件: str, 大纲文件: str | None = None) -> None:
    章节路径 = Path(章节文件)
    if not 章节路径.is_file():
        print(f"找不到章节文件：{章节路径}")
        sys.exit(1)

    全文 = 读文本(章节路径)
    待确认切分 = re.split(r"\n#+\s*待确认事项\b|\n\*\*待确认事项\*\*", 全文, maxsplit=1)
    正文主体 = 待确认切分[0]
    含待确认尾注 = len(待确认切分) > 1

    行列表 = 正文主体.splitlines()
    段落 = [l.strip() for l in 行列表 if l.strip() and not 标题行正则.match(l)]

    汉字数 = 数汉字(正文主体)
    含标点数 = 数含标点(正文主体)

    项目根 = 定位项目根(章节路径)
    目标区间 = 解析本书规则(项目根 / "00-写作规则.md") if 项目根 else None

    print(f"【字数统计】纯汉字：{汉字数} ｜ 含标点去空白：{含标点数}（平台后台口径接近后者）")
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
    if 大纲文件 and Path(大纲文件).is_file():
        比对来源.append(("04-大纲(当前细纲)", Path(大纲文件)))
    elif 项目根 and (项目根 / "04-大纲.md").is_file():
        比对来源.append(("04-大纲(当前细纲)", 项目根 / "04-大纲.md"))

    章号匹配 = re.search(r"第(\d+)章", 章节路径.name)
    if 项目根 and 章号匹配:
        处境卡路径 = 项目根 / "待确认" / f"第{章号匹配.group(1)}章-处境卡.md"
        if 处境卡路径.is_file():
            比对来源.append((处境卡路径.name, 处境卡路径))

    for 名称, 路径 in 比对来源:
        源文本 = 读文本(路径)
        if "04-大纲" in 名称:
            源文本 = 提取当前细纲段(源文本)
        # 只拿正文段落比，章名不算：细纲里也写着同样的章名，连着下一段的头几个字会被误报成照抄。
        重合列表 = 连续重合("\n".join(段落), 源文本, 窗口=12)
        if 重合列表:
            print(f"【照抄预警】与 {名称} 存在 {len(重合列表)} 处连续≥12字原样重合（请化为现场动作与对白，勿直接搬大纲句）：")
            for 句 in 重合列表[:6]:
                print(f"  - {句}")

    if 项目根:
        print("【长篇档案体检】")
        for 行 in 体检项目档案(项目根):
            print("  " + 行)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    解析器 = argparse.ArgumentParser(description="阿序AI 长篇小说工作流 6.0 只读辅助检查脚本")
    解析器.add_argument("章节文件", help="初稿或候选正文路径")
    解析器.add_argument("大纲文件", nargs="?", help="可选：04-大纲.md 路径")
    参数 = 解析器.parse_args()
    main(参数.章节文件, 参数.大纲文件)
