#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PRD 只读静态质量检查：飞书排版、标题深度、越界写接口、黑话、技术废话、页面拆分与精简度扫描。

用法:
  python scripts/check_prd.py <PRD_Markdown文件路径> [--strict] [--json]

退出码:
  0 = 无 E 级错误；--strict 模式下同时要求无 W 级告警
  1 = 检查未通过
  2 = 输入路径非法、不存在或无法读取

仅只读检查本地 Markdown 文件，不修改任何文件，不联网。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

BANNED_JARGON = (
    "同源锚定",
    "数据契约",
    "封闭式骨架",
    "页面拓扑",
    "增量涟漪",
    "强阻断弹窗",
    "异构多模态",
    "多模态作答",
    "体验流畅",
    "操作简单",
    "页面美观",
    "合理展示",
    "适当校验",
    "视情况处理",
    "根据实际情况处理",
    "抓手",
    "赋能",
    "落库",
)

# 仅拦截普通同步接口通用工程废话，不误杀 AI 异步任务的业务级自动重试/超时/轮询
TECH_BOILERPLATE = (
    "HTTP 500",
    "500异常",
    "5xx",
    "网络请求失败",
    "接口超时提示重试",
    "防抖防连点",
    "防重复点击",
    "去除首尾空格",
    "服务器异常请稍后重试",
)

# 功能正文中常见的动机解释与啰嗦套话（跳过需求背景/概述区）
VERBOSE_FILLERS = (
    "为了防止",
    "为了避免",
    "以避免用户",
    "以避免出现",
    "以防止用户",
    "从而提升",
    "从而降低",
    "从而避免",
    "需要注意的是",
    "需要说明的是",
    "在此情况下",
    "进行相应的",
    "不做任何修改",
    "不做任何处理",
    "请您耐心等待",
)

API_OR_DDL_PATTERNS = (
    (re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/[\w/{}.-]+"), "疑似越界编写后端 API 路由"),
    (re.compile(r"\bCREATE\s+TABLE\b", re.I), "疑似越界编写数据库建表 DDL"),
    (re.compile(r"\bALTER\s+TABLE\b", re.I), "疑似越界编写数据库变更 DDL"),
    (re.compile(r"\b(?:VARCHAR|BIGINT|TINYINT|DECIMAL)\s*\(", re.I), "疑似越界编写数据库字段类型"),
)

PLACEHOLDER_PATTERNS = (
    re.compile(r"\[(?:项目 / 需求名称|页面标准名称|字段名|标准名称|角色 A|状态一|模块一名称)\]"),
    re.compile(r"\[(?:YYYY-MM-DD|V1\.0|姓名)\]"),
)

UNRESOLVED_MARKS = (
    "[建议文案]",
    "[待确认]",
    "[待补充]",
)

HEADING_1_2_RE = re.compile(r"^#{1,2}\s+(.+)$")
HEADING_4_PLUS = re.compile(r"^#{4,}\s+(.+)$")
HEADING_3_RE = re.compile(r"^###\s+(.+)$")
DEMOTED_PAGE_RE = re.compile(r"(?:详情页|修改页|编辑页|预览页|审核页|列表页|工作台)(?:[（(][^）)\n]+[）)])?$")
MODAL_OR_SECTION_RE = re.compile(r"(?:弹窗|抽屉|浮层|面板|区域|区)$")
MIXED_PERSPECTIVE_RE = re.compile(
    r"(?:按视角|视角差异|普通[^\s，。；：、]{0,6}视角|提交人视角|审核员视角|管理员视角)"
)
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
MERMAID_UNQUOTED_PAREN = re.compile(r"^\s*[A-Za-z0-9_]+\[[^\"\]\n]*[（(][^\"\]\n]*\]")
TOAST_TIP_RE = re.compile(r"(?<!弹窗)(?:顶部)?提示[：:]?\s*`?[“\"「]([^”\"」\n]+)[”\"」]`?")

MAX_PARAGRAPH_CHARS = 135
MAX_TOAST_CHARS = 22


def count_table_cols(line: str) -> int:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return len(stripped.split("|"))


def plain_length(line: str) -> int:
    cleaned = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = cleaned.replace("**", "").replace("`", "")
    return len(cleaned.strip())


def inspect_prd(path: Path) -> tuple[list[dict], dict[str, object]]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    items: list[dict] = []

    def add(level: str, code: str, line_no: int, msg: str) -> None:
        items.append({"level": level, "code": code, "line": line_no, "msg": msg})

    in_code_block = False
    code_lang = ""
    mermaid_is_state = False
    mermaid_blocks = 0
    max_table_cols = 0
    in_background_section = False

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_code_block:
                in_code_block = True
                code_lang = stripped[3:].strip().lower()
                mermaid_is_state = False
                if code_lang == "mermaid":
                    mermaid_blocks += 1
            else:
                in_code_block = False
                code_lang = ""
                mermaid_is_state = False
            continue

        if in_code_block:
            if code_lang == "mermaid":
                if stripped.startswith("stateDiagram"):
                    mermaid_is_state = True
                if not mermaid_is_state and MERMAID_UNQUOTED_PAREN.search(line):
                    add("W", "W03", idx, "Mermaid 节点文本包含括号且未用英文双引号包裹，飞书或渲染器可能报错")
            elif code_lang in ("sql", "json", "http"):
                for pat, desc in API_OR_DDL_PATTERNS:
                    if pat.search(line):
                        add("E", "E03", idx, f"{desc}: {stripped[:60]}")
                        break
            continue

        h12_match = HEADING_1_2_RE.match(line)
        if h12_match:
            title_text = h12_match.group(1).strip()
            in_background_section = any(k in title_text for k in ("需求概述", "需求背景", "文档信息"))

        if HEADING_4_PLUS.match(line):
            add("E", "E01", idx, f"标题层级超过三级（飞书大纲过深）: {stripped[:50]}")

        h3_match = HEADING_3_RE.match(line)
        if h3_match:
            h3_title = h3_match.group(1).strip()
            if DEMOTED_PAGE_RE.search(h3_title) and not MODAL_OR_SECTION_RE.search(h3_title):
                add(
                    "W",
                    "W05",
                    idx,
                    f"疑似将独立页面降级为三级小节「{h3_title}」，建议升格为二级标题（##）与列表页平级",
                )

        if MIXED_PERSPECTIVE_RE.search(line):
            add(
                "W",
                "W06",
                idx,
                "检测到按角色视角拆分页面描述，请确认是否为不同入口或不同核心任务的独立页面；若是，应拆为独立二级章节",
            )

        if TABLE_SEP_RE.match(line):
            cols = count_table_cols(line)
            max_table_cols = max(max_table_cols, cols)
            if cols > 4:
                add("E", "E02", idx, f"表格列数为 {cols} 列，超过飞书友好上限（4 列）")

        for pat, desc in API_OR_DDL_PATTERNS:
            if pat.search(line):
                add("E", "E03", idx, f"{desc}: {stripped[:60]}")
                break

        for pat in PLACEHOLDER_PATTERNS:
            match = pat.search(line)
            if match:
                add("E", "E04", idx, f"存在未替换模板占位符: {match.group(0)}")
                break

        for word in BANNED_JARGON:
            if word in line:
                add("W", "W01", idx, f"命中禁用黑话或模糊空话“{word}”，请改写为精准人话")

        for phrase in TECH_BOILERPLATE:
            if phrase in line:
                add("W", "W02", idx, f"命中通用技术废话“{phrase}”，如非业务状态变更请删除")

        for mark in UNRESOLVED_MARKS:
            if mark in line:
                add("W", "W04", idx, f"正文遗留未确认标记“{mark}”，建议在审原型阶段先与用户敲定")

        # W07: 正文单段/单条超长检查（排除表格、标题、引用与分隔线）
        if stripped and not stripped.startswith(("|", "#", ">", "---")):
            plen = plain_length(line)
            if plen > MAX_PARAGRAPH_CHARS:
                add(
                    "W",
                    "W07",
                    idx,
                    f"单条/单段长达 {plen} 字（超 {MAX_PARAGRAPH_CHARS} 字），建议拆为编号短步、子项或 2~3 列条件结果表",
                )

        # W08: 功能区动机解释与啰嗦套话检查（需求概述/背景区除外）
        if not in_background_section and "需求背景" not in line:
            for filler in VERBOSE_FILLERS:
                if filler in line:
                    add(
                        "W",
                        "W08",
                        idx,
                        f"命中动机解释或啰嗦套话“{filler}”，功能细则仅保留「条件 -> 动作 -> 结果」",
                    )

        # W09: 操作顶部提示文案字数红线检查
        for tip_match in TOAST_TIP_RE.finditer(line):
            tip_text = tip_match.group(1).strip()
            if len(tip_text) > MAX_TOAST_CHARS:
                add(
                    "W",
                    "W09",
                    idx,
                    f"操作提示文案“{tip_text[:20]}…”长达 {len(tip_text)} 字（超 {MAX_TOAST_CHARS} 字），建议压至 20 字以内",
                )

    if mermaid_blocks == 0:
        add("W", "W03", 1, "未检测到 Mermaid 业务流程图代码块（```mermaid）")

    stats: dict[str, object] = {
        "file": str(path),
        "lines": len(lines),
        "mermaid_blocks": mermaid_blocks,
        "max_table_cols": max_table_cols,
        "errors": sum(1 for x in items if x["level"] == "E"),
        "warnings": sum(1 for x in items if x["level"] == "W"),
    }
    return items, stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="只读校验 Markdown PRD 的飞书排版、极简压缩、Mermaid 语法与反越界红线"
    )
    parser.add_argument("prd_path", help="待检查的 Markdown PRD 文件路径")
    parser.add_argument("--strict", action="store_true", help="将 W 级告警也视为校验失败")
    parser.add_argument("--json", action="store_true", help="向 stdout 输出结构化 JSON 报告")
    args = parser.parse_args()

    raw_path = args.prd_path
    if ".." in Path(raw_path).parts:
        print(
            "参数错误: 路径不允许包含上级穿越段 '..'。请传入规范路径，例如: python scripts/check_prd.py ./order-prd.md",
            file=sys.stderr,
        )
        return 2

    target = Path(raw_path).expanduser().resolve()
    if not target.exists() or not target.is_file():
        print(
            f"输入不存在或不是文件: {raw_path}。期望传入已存在的 .md 文件路径，例如: python scripts/check_prd.py ./order-prd.md",
            file=sys.stderr,
        )
        return 2

    try:
        items, stats = inspect_prd(target)
    except OSError as exc:
        print(f"读取文件失败: {exc}", file=sys.stderr)
        return 2

    errors = [x for x in items if x["level"] == "E"]
    warnings = [x for x in items if x["level"] == "W"]
    passed = (len(errors) == 0) and (not args.strict or len(warnings) == 0)

    if args.json:
        print(json.dumps({"valid": passed, "stats": stats, "items": items}, ensure_ascii=False, indent=2))
    else:
        print("=" * 60)
        print("PRD 静态质量检查报告")
        print("=" * 60)
        for key, value in stats.items():
            print(f"  {key}: {value}")
        print("-" * 60)
        if not items:
            print("  PASS  全部检查项通过")
        for item in items:
            print(f"  [{item['level']}] {item['code']} L{item['line']}  {item['msg']}")
        print("-" * 60)
        print(f"  RESULT {'PASS' if passed else 'FAIL'}")

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
