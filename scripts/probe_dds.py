#!/usr/bin/env python3
"""
DDS 设计稿探针：验证 /api/project/images、store_schema_revise 与 lanhuimage 切图提取。

用法：
    .venv/bin/python scripts/probe_dds.py             # 联网探测，失败时自动转离线 fixture
    .venv/bin/python scripts/probe_dds.py --offline   # 仅用 tests/fixtures/schema_home.json

注意：脚本不会打印 Cookie/Token。
"""

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import lanhu_mcp_server as s  # noqa: E402

PROJECT_ID = "acde7c14-77ca-47c8-bd27-1f7117584cc8"
HOME_IMAGE_ID = "3f0d6312-27fa-4276-8aaf-62f3a1445155"
HOME_PAGE = "主页面-1210"
EXTRA_PAGES = [
    "积分抽奖页-01-1207",
    "纪念票根-生成并分享-NOX",
    "新年彩蛋-集章页-未点亮",
]
FIXTURE = ROOT / "tests" / "fixtures" / "schema_home.json"

failures: list[str] = []


def check(name: str, condition: bool, detail: str = ""):
    status = "PASS" if condition else "FAIL"
    suffix = f" - {detail}" if detail else ""
    print(f"[{status}] {name}{suffix}")
    if not condition:
        failures.append(name)


def safe_error(error: Exception) -> str:
    """错误信息里去掉可能的 user_token。"""
    return re.sub(r"user_token=[^;\s]+", "user_token=<redacted>", str(error))[:300]


def verify_home_schema(schema: dict):
    html = s.convert_lanhu_to_html(schema)
    img_count = html.count("<img")
    span_count = html.count("<span")
    check("主页面 schema 转 HTML 长度 > 10000", len(html) > 10000, f"实际 {len(html)}")
    check("主页面 HTML img 标签 18 个", img_count == 18, f"实际 {img_count}")
    check("主页面 HTML span 标签 21 个", span_count == 21, f"实际 {span_count}")


def run_offline():
    print("[INFO] 离线模式：使用 tests/fixtures/schema_home.json")
    schema = json.loads(FIXTURE.read_text(encoding="utf-8"))
    slices = s._extract_dds_slices(schema)
    check("主页面 fixture 切图 >= 15", len(slices) >= 15, f"实际 {len(slices)}")
    check(
        "切图均含 download_url/size/position/layer_path",
        all(
            item.get("download_url")
            and item.get("size") != "unknown"
            and "position" in item
            and item.get("layer_path")
            for item in slices
        ),
    )
    verify_home_schema(schema)


async def run_online():
    extractor = s.LanhuExtractor()
    try:
        images = await extractor._fetch_project_images(PROJECT_ID)
        check("设计列表 34 个", len(images) == 34, f"实际 {len(images)}")

        home = next((img for img in images if img.get("id") == HOME_IMAGE_ID), None)
        check("设计列表包含主页面-1210", home is not None)
        if home is None:
            return

        home_slices = await extractor.get_design_slices_info(
            HOME_IMAGE_ID, project_id=PROJECT_ID
        )
        check("DDS 分支命中", home_slices.get("source") == "dds", home_slices.get("source", ""))
        check(
            "主页面-1210 切图 >= 15",
            home_slices.get("total_slices", 0) >= 15,
            f"实际 {home_slices.get('total_slices')}",
        )

        schema = await extractor.get_design_schema_json(HOME_IMAGE_ID, project_id=PROJECT_ID)
        verify_home_schema(schema)

        for page_name in EXTRA_PAGES:
            image = next((img for img in images if img.get("name") == page_name), None)
            if image is None:
                check(f"找到页面 {page_name}", False)
                continue
            page_slices = await extractor.get_design_slices_info(
                image["id"], project_id=PROJECT_ID
            )
            page_schema = await extractor.get_design_schema_json(
                image["id"], project_id=PROJECT_ID
            )
            html = s.convert_lanhu_to_html(page_schema)
            print(
                f"[INFO] {page_name}: 切图 {page_slices.get('total_slices')}，"
                f"HTML {len(html)} 字符，img {html.count('<img')}，"
                f"span {html.count('<span')}"
            )
            check(
                f"{page_name} 切图非空",
                page_slices.get("total_slices", 0) > 0,
                f"实际 {page_slices.get('total_slices')}",
            )
            check(
                f"{page_name} schema 转 HTML 非空",
                len(html) > 0,
                f"实际 {len(html)}",
            )
    finally:
        await extractor.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="DDS 设计稿探针")
    parser.add_argument("--offline", action="store_true", help="只用离线 fixture，不访问网络")
    args = parser.parse_args()

    if args.offline:
        run_offline()
    elif not re.search(r"user_token=([^;]+)", s.DDS_COOKIE or ""):
        print("[SKIP] DDS_COOKIE 缺少 user_token，跳过联网断言，转离线 fixture")
        run_offline()
    else:
        try:
            asyncio.run(run_online())
        except Exception as error:
            print(f"[SKIP] DDS 联网探测不可用，转离线 fixture: {safe_error(error)}")
            run_offline()

    if failures:
        print(f"\n[FAIL] {len(failures)} 项未通过: {', '.join(failures)}")
        return 1
    print("\n[PASS] 全部断言通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
