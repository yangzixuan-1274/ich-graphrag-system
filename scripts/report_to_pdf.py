# -*- coding: utf-8 -*-
"""将 docs/REPORT.md 渲染为 A4 版式 PDF。

依赖：markdown、playwright（chromium）、pymupdf
用法：python scripts/report_to_pdf.py [--md docs/REPORT.md] [--out docs/xxx.pdf]
"""
import argparse
import asyncio
import io
import pathlib
import re

import markdown
from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_OUT = "非遗知识图谱智能问答与关联分析系统.pdf"

CSS = r"""
@page { size: A4; }
html { -webkit-print-color-adjust: exact; }
body { font-family: "Times New Roman", "SimSun", "宋体", serif; font-size: 10.5pt;
       line-height: 1.72; color: #1a1a1a; margin: 0; text-align: justify; }
h1, h2, h3, h4 { font-family: "Microsoft YaHei", "微软雅黑", "SimHei", sans-serif; color: #111; }
h2 { font-size: 15pt; margin: 0 0 10pt; padding-bottom: 5pt; border-bottom: 1.6pt solid #24405e;
     page-break-before: always; page-break-after: avoid; }
h2:first-of-type { page-break-before: auto; }
h3 { font-size: 11.5pt; margin: 14pt 0 6pt; color: #1c3550; page-break-after: avoid; }
p { margin: 0 0 7pt; }
strong { font-family: "Microsoft YaHei", "微软雅黑", sans-serif; }
ul, ol { margin: 0 0 7pt 0; padding-left: 20pt; }
li { margin-bottom: 3pt; }
code { font-family: Consolas, "Courier New", monospace; font-size: 9pt; background: #f2f4f7;
       padding: 1px 3px; border-radius: 2px; }
pre { background: #f7f9fb; border: 0.6pt solid #d7dee6; border-left: 2.4pt solid #24405e;
      padding: 7pt 9pt; margin: 6pt 0 9pt; page-break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 8.6pt; line-height: 1.5;
           white-space: pre-wrap; word-break: break-all; }
table { width: 100%; border-collapse: collapse; margin: 5pt 0 10pt; font-size: 9pt; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 0.6pt solid #b9c4d0; padding: 3.6pt 5pt; vertical-align: top;
         text-align: left; word-break: break-word; }
th { background: #eaeef3; font-family: "Microsoft YaHei", sans-serif; font-weight: 600; }
td code, th code { font-size: 8.4pt; }
img { display: block; max-width: 100%; max-height: 198mm; margin: 6pt auto 4pt;
      page-break-inside: avoid; }
a { color: #1a4f8a; text-decoration: none; }
hr { border: none; border-top: 0.6pt solid #cfd6dd; margin: 10pt 0; }
blockquote { margin: 0 0 8pt; padding: 4pt 0 4pt 10pt; border-left: 2pt solid #b9c4d0;
             color: #33475b; }

.cover { height: 247mm; display: flex; flex-direction: column; justify-content: center;
         align-items: center; text-align: center; page-break-after: always; }
.cover .title { font-family: "Microsoft YaHei", "微软雅黑", sans-serif; font-size: 27pt;
                font-weight: 700; line-height: 1.55; color: #12263c; max-width: 152mm; }
.cover .rule { width: 46mm; height: 2.6pt; background: #24405e; margin: 20pt 0; }
"""


def build_html(md_path: pathlib.Path) -> tuple[str, str]:
    lines = io.open(md_path, encoding="utf-8").read().split("\n")
    title = ""
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            title = ln[2:].strip()
            lines.pop(i)
            break

    body = markdown.markdown(
        "\n".join(lines),
        extensions=["tables", "fenced_code", "sane_lists", "attr_list", "md_in_html"],
        output_format="html5",
    )

    def to_uri(m):
        return 'src="%s"' % (md_path.parent / m.group(1)).resolve().as_uri()

    body = re.sub(r'src="([^"]+)"', to_uri, body)

    cover = f"""
<div class="cover">
  <div class="title">{title}</div>
  <div class="rule"></div>
</div>
"""
    html = (f'<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"/>'
            f"<title>{title}</title><style>{CSS}</style></head>"
            f"<body>{cover}{body}</body></html>")
    return title, html


async def render(html_path: pathlib.Path, out_path: pathlib.Path) -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.goto(html_path.as_uri(), wait_until="load")
        await page.wait_for_timeout(1200)
        await page.pdf(
            path=str(out_path),
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template=('<div style="width:100%;font-size:8px;color:#8a97a4;'
                             'font-family:Microsoft YaHei;padding:0 18mm;text-align:right;">'
                             '非遗知识图谱智能问答与关联分析系统</div>'),
            footer_template=('<div style="width:100%;font-size:8.5px;color:#6b7a88;'
                             'font-family:Microsoft YaHei;padding:0 18mm;text-align:center;">'
                             '<span class="pageNumber"></span> / <span class="totalPages"></span></div>'),
            margin={"top": "20mm", "bottom": "16mm", "left": "18mm", "right": "18mm"},
        )
        await browser.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", default=str(ROOT / "docs" / "REPORT.md"))
    ap.add_argument("--out", default=str(ROOT / "docs" / DEFAULT_OUT))
    args = ap.parse_args()

    md_path, out_path = pathlib.Path(args.md), pathlib.Path(args.out)
    tmp_html = out_path.with_suffix(".build.html")
    _, html = build_html(md_path)
    io.open(tmp_html, "w", encoding="utf-8", newline="\n").write(html)
    try:
        asyncio.run(render(tmp_html, out_path))
    finally:
        tmp_html.unlink(missing_ok=True)

    import pymupdf

    with pymupdf.open(out_path) as doc:
        print(f"{out_path.name}: {doc.page_count} 页, "
              f"{out_path.stat().st_size / 1048576:.2f} MB")


if __name__ == "__main__":
    main()
