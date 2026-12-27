"""编辑只读回查。找和知情限本书已采用的正文，两场只取明确点名的两段。"""
import argparse
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import sys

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

def digest(lines):
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def corpus(a):
    root = project(a.book)
    approved(root, a.limit)
    need(1 <= a.stop <= a.limit, "截至章必须在已采用范围内")
    names = chapters(root, 1, a.stop)
    need(sum(p.lstat().st_size for p in names.values()) <= 64 * 1024 * 1024,
         "本次范围超过 64 MiB，请手动分段核对")
    results = {}
    for n, path in names.items():
        if n == a.stop and a.end is not None:
            need(a.end > 0, "截至行超出该章")
            lines = []
            with plain(path).open("rb") as stream:
                for _ in range(a.end):
                    raw = stream.readline()
                    need(raw, "截至行超出该章")
                    line = raw.decode("utf-8-sig").rstrip("\r\n")
                    need(not re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", line), "行内有异常控制字符")
                    lines.append(line)
        else:
            lines = read(path, 256 * 1024).splitlines()
        check_chapter(n, lines)
        results[n] = lines
    return results


def within(root, value):
    # 先按路径拼写确认在本书内，核对前不读目标。
    path = Path(value)
    path = local(path if path.is_absolute() else root / path)
    need(path.is_relative_to(root), "只能使用本书目录内的材料")
    return path


def body(lines):
    for i, s in enumerate(lines, 1):
        if i > 1 and s.strip() and not s.lstrip().startswith("#"):
            yield i, s


def find(a):
    pages = corpus(a)
    need(all(x.strip() for x in a.words), "请给非空原词")
    out = []
    for n, lines in pages.items():
        hits = [(i,s,[x for x in dict.fromkeys(a.words) if x in s]) for i,s in body(lines)]
        found = {w for _,_,ws in hits for w in ws}
        if not found or (a.together and found != set(a.words)):
            continue
        out.extend([n,i,ws,s] for i,s,ws in hits if ws)
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("\n".join(f"第{n:03}章 L{i} {s}" for n,i,_,s in out)
              or "本范围未找到原词。改查原话、物件或当场称呼，不能据此判定没发生。")


def trace(a):
    pages = corpus(a)
    root = project(a.book)
    source = within(root, a.notes)
    need(source.parent == root / "审读" and source.suffix == ".json", "摘记只能选本书审读目录下的 JSON")
    note = json.loads(read(source, 256 * 1024))
    need(isinstance(note.get("片段"), list) and len(note["片段"]) <= 1000, "请分批核对摘记")
    people = note["人物"]
    need(isinstance(people,list) and all(isinstance(p,str) and p.strip() for p in people)
         and a.who in people and len(set(people)) == len(people), "人物名单缺名、重名或无此人")
    saved = note.get("据", {})
    if a.save:
        need(a.end is None and not saved and all(0 < r["章"] <= a.stop for r in note["片段"]),
             "留据用覆盖全部选段的完整章，已留据或只查到半章请直接查")
    evidence, changed, kept = [], set(), {}
    for rec in note["片段"]:
        n = rec["章"]
        need(type(n) is int and n > 0, "请用正文章号")
        if n > a.stop:
            continue
        line = rec["行"]
        need(type(line) is int and line > 1, "请给原文行号")
        if n == a.stop and a.end is not None and line > a.end:
            continue
        # 先截断，再核出处，未来的角色、内容、缺失信息都不进输出。
        who, kind = rec["谁"], rec["途径"]
        need(who in people, "片段引用了名单外的人")
        need(kind in ("亲历","听说","受托","误信","待证"), "未知途径")
        if kind == "受托":
            need(rec.get("捎给") in people and rec["捎给"] != who, "核对托话的去向")
        if who != a.who and not a.save:
            continue
        lines = pages[n]
        key = f"{n}.{line}.{who}.{kind}." + digest([json.dumps(rec, sort_keys=True)])
        fp = digest(lines[:line])
        if "据" in note and saved.get(key) != fp:
            changed.add(n)
            continue
        q = rec["原句"]
        need(isinstance(q,str) and q.strip() and str(rec["内容"]).strip(), "缺原句或内容")
        matches = [i for i,s in body(lines) if q in s]
        need(matches == [line] and lines[line-1].count(q) == 1, f"第{n}章 L{line} 原句已移、缺失或不唯一，重读后换更完整的原话")
        kept[key] = fp
        if who != a.who:
            continue
        dest = "，拟捎给"+rec["捎给"] if kind=="受托" else ""
        evidence.append((n,line,f"第{n:03}章 L{line} [{kind}{dest}] {rec['内容']} ｜{q}"))
    if a.save:
        note["据"] = kept
        print(json.dumps(note, ensure_ascii=False, indent=2))
        return
    print(f"{a.who} · 截至第{a.stop}章" + (f" L{a.end}" if a.end else "") + " · 按原文出现次序")
    for _,_,s in sorted(evidence):
        print(s)
    if changed:
        raise ValueError("第"+"、".join(map(str,sorted(changed)))+"章出处已变，相关意见及依赖它的判断待核")
    if not evidence:
        print("此范围没有该人的已核片段。不能断定不知情。")
    print("只核原句与位置。听说或误信不等于属实，受托不算对方收到，待证不作事实。")


def scene(root, path, cue):
    file = within(root, path)
    folders = (root / "待确认", root / "待确认" / "已处理", root / "正文")
    need(file == root / "04-大纲.md" or (file.parent in folders and file.suffix == ".md"),
         "只对照本书大纲、待确认稿或已采用章节")
    if file.parent == root / "正文":
        match = re.fullmatch(r"第([0-9]{1,7})章\.md", file.name)
        need(match and 1 <= int(match[1]) <= approved(root), "请核对已采用范围")
        n = int(match[1])
        need(chapters(root, n, n)[n] == file, "请核对章号")
    lines = read(file).splitlines()
    if file.parent == root / "正文":
        check_chapter(n, lines)
    span = re.fullmatch(r"L(\d+)(?:-(\d+))?",cue)
    if span:
        i,j = int(span[1]),int(span[2] or span[1])
        need(1 <= i <= j <= len(lines),"取段范围有误")
    else:
        need(cue.strip(),"请给原句或 L起行-末行")
        hits = [k for k,s in enumerate(lines,1) if cue in s]
        need(len(hits)==1 and lines[hits[0]-1].count(cue)==1,"定位原句缺失或不唯一，换更完整的原句或核原文行号")
        i = j = hits[0]
    text = "\n".join(lines[i-1:j])
    need(0 < len(text.strip()) and len(text) <= 6000, "片段为空或超过 6000 字符，请缩小范围")
    return f"{file.relative_to(root)} L{i}-{j}", text


def compare(a):
    root = project(a.book)
    first, second = scene(root, *a.first), scene(root, *a.second)
    print("对照范围　"+a.mode)
    for i,(src,txt) in enumerate((first,second)):
        print("\n"+("前一场" if i==0 else "后一场") + "　"+src)
        print(txt)
        if a.actions:
            print("编辑归纳　"+a.actions[i]+" → "+a.effects[i])
    echo = []
    for x,_,length in SequenceMatcher(None,first[1],second[1],autojunk=True).get_matching_blocks():
        for phrase in re.findall(r"[\u3400-\u9fffA-Za-z0-9]{3,}",first[1][x:x+length]):
            if phrase not in echo:
                echo.append(phrase)
    if echo:
        print("可回查的相同字面（节选）　"+"、".join(sorted(echo,key=len,reverse=True)[:8]))
    if a.actions:
        same = a.actions[0].strip() == a.actions[1].strip()
        result = a.effects[0].strip() == a.effects[1].strip()
        if same:
            print("两次选择相同。"+("后果也相同，回看读者从哪儿开始猜中。" if result else "后果有别，复核转机是否仍靠同一个动作。"))
        elif result:
            print("去处相同，选择不同。先看人物这次本来还能怎么做。")
        else:
            print("两次归纳有别，回原文看行动和代价是否真变了。")
    if a.mode == "前后":
        print("抽掉前一场以后　"+(a.remove or "谁还能照办，谁已办不到？仅有先后，因果待核。"))
    else:
        print("两稿分开看，不能把一稿的经历带进另一稿。")
    print("初读　"+(a.reader or "未附初读依据，不推断读者想跳。"))


def main():
    need(all(all(c.isprintable() for c in arg) for arg in sys.argv), "参数含特殊控制字符")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd",required=True)
    for cmd in ("找","知情"):
        p = sub.add_parser(cmd)
        p.add_argument("--书",dest="book",type=Path,default=Path.cwd())
        p.add_argument("--已采用到",dest="limit",type=int,required=True)
        p.add_argument("--截至",dest="stop",type=int,required=True)
        p.add_argument("--截至行",dest="end",type=int)
        if cmd == "找":
            p.add_argument("words",nargs="+",help="逐行按原词查，可并列称呼、原话和物件")
            p.add_argument("--同章",dest="together",action="store_true")
            p.add_argument("--json",action="store_true",help="每行含章、行、命中词和原文")
        else:
            p.add_argument("notes",type=Path,help="编辑临时摘记 JSON")
            p.add_argument("--谁",dest="who",required=True)
            p.add_argument("--留据", dest="save", action="store_true", help="核验所有摘记并只在终端显示带出处指纹的完整 JSON")
    p = sub.add_parser("两场",help="从两个指定原件并排取段，判断由编辑提供")
    p.add_argument("--书", dest="book", type=Path, default=Path.cwd())
    p.add_argument("--前",dest="first",nargs=2,required=True,metavar=("文件","原句或L起-止"))
    p.add_argument("--后",dest="second",nargs=2,required=True,metavar=("文件","原句或L起-止"))
    p.add_argument("--关系",dest="mode",choices=["前后","异稿"],required=True)
    p.add_argument("--动作",dest="actions",nargs=2)
    p.add_argument("--后果",dest="effects",nargs=2)
    p.add_argument("--拿掉",dest="remove")
    p.add_argument("--初读",dest="reader")
    a = parser.parse_args()
    if a.cmd == "两场":
        need(bool(a.actions)==bool(a.effects),"动作与后果成对给，或都不填")
        need(a.mode=="前后" or not a.remove, "异稿不串成前因后果")
    {"找":find,"知情":trace,"两场":compare}[a.cmd](a)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except UnicodeError:
        sys.exit("未完成，请使用 UTF-8 纯文本。")
    except OSError:
        sys.exit("未完成，请检查本书文件、路径和读取权限。")
    except (KeyError, TypeError, AttributeError, IndexError, RecursionError, json.JSONDecodeError):
        sys.exit("未完成，请核实摘记的 JSON 格式与必填字段。")
    except ValueError as exc:
        sys.exit(f"未完成　{exc}")
