# -*- coding: utf-8 -*-
"""红态取证：复现"部分门绿拼凑整包过"的错乱现场（修复前的后端）。

四个错乱场景：
  1. 安检未跑，摘要却写整包通过（三门绿 + 第四门未跑）。
  2. 跨工况拼凑：越界演练的安检红残留，与正弦安全弦的三门绿拼在一屏。
  3. 旁侧演练洗白：烫手稳定比红台被一次"安检净跑"演练的副产物洗成整包过。
  4. 切换弦册挪用：正弦安全弦的旧安检净态被轻拨安全弦直接挪用。

每个场景留存 API 原始响应与导出摘要，落盘为红态样本。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:13040"
OUT_DIR = Path("/workspace/data-run/evidence")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(base_url=BASE, timeout=120.0)
    scenes: dict[str, object] = {}

    status0 = client.get("/api/status").json()
    scenes["开轮状态"] = status0

    # 场景 1：只推进求解，安检未跑，摘要却写整包通过
    s1_solve = client.post("/api/solve", json={"编号": "sine_safe"}).json()
    s1_export = client.get("/api/export").json()
    scenes["场景1_安检未跑却整包通过"] = {
        "求解响应门闩": s1_solve["门闩"],
        "导出摘要文本": s1_export["文本"],
        "错乱点": "内存安检从未跑过，导出摘要却写 总通过：是",
    }

    # 场景 2：越界演练安检红残留 + 正弦安全弦三门绿，跨工况拼在一屏
    s2_asan = client.post("/api/asan", json={"编号": "oob_drill"}).json()
    s2_solve = client.post("/api/solve", json={"编号": "sine_safe"}).json()
    s2_last = client.get("/api/last").json()
    s2_export = client.get("/api/export").json()
    scenes["场景2_跨工况拼凑"] = {
        "越界安检响应": {"安检净": s2_asan["结果"].get("安检净"), "安检说明": s2_asan["结果"].get("安检说明")},
        "正弦求解响应门闩": s2_solve["门闩"],
        "闸列现状": s2_last["门闩"],
        "导出摘要文本": s2_export["文本"],
        "错乱点": "正弦安全弦三门绿与越界演练的安检红同屏，摘要仍写 总通过：是",
    }

    # 场景 3：烫手红台被旁侧"安检净跑"演练洗白
    s3_solve = client.post("/api/solve", json={"编号": "cfl_hot"}).json()
    s3_drill = client.post("/api/drill", json={"编号": "drill_asan_clean"}).json()
    s3_last = client.get("/api/last").json()
    s3_export = client.get("/api/export").json()
    scenes["场景3_旁侧演练洗白"] = {
        "烫手求解门闩": s3_solve["门闩"],
        "演练通过": s3_drill.get("演练通过"),
        "演练后门闩": s3_last["门闩"],
        "演练后导出摘要": s3_export["文本"],
        "错乱点": "台面本是稳定比烫手红，旁侧演练跑过安检净跑后台面被洗成整包过",
    }

    # 场景 4：切换弦册挪用旧安检净态
    client.post("/api/solve", json={"编号": "sine_safe"})
    client.post("/api/asan", json={"编号": "sine_safe"})
    s4_solve = client.post("/api/solve", json={"编号": "pluck_safe"}).json()
    s4_export = client.get("/api/export").json()
    scenes["场景4_切换弦册挪用旧净态"] = {
        "轻拨求解响应门闩": s4_solve["门闩"],
        "导出摘要文本": s4_export["文本"],
        "错乱点": "轻拨安全弦本轮从未安检，内存安检灯却借正弦安全弦的旧净态转绿，摘要写 总通过：是",
    }

    status1 = client.get("/api/status").json()
    scenes["收轮状态"] = status1

    ts = datetime.now(timezone.utc).astimezone()
    sample = {
        "样本类型": "红态样本",
        "样本说明": "部分门绿拼凑整包过的错乱现场（修复前后端实测）",
        "落盘时刻": ts.isoformat(),
        "落盘时刻Unix": ts.timestamp(),
        "场景": scenes,
    }
    stamp = ts.strftime("%Y%m%dT%H%M%S")
    out = OUT_DIR / f"红态样本-{stamp}.json"
    out.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
    txt = OUT_DIR / f"红态样本-{stamp}.txt"
    lines = [
        f"红态样本 · 部分门绿拼凑整包过 · 落盘时刻 {ts.isoformat()}",
        "",
        "== 场景1：安检未跑，摘要却写整包通过 ==",
        scenes["场景1_安检未跑却整包通过"]["导出摘要文本"],
        "",
        "== 场景2：跨工况拼凑（安检红残留 + 三门绿）==",
        scenes["场景2_跨工况拼凑"]["导出摘要文本"],
        "",
        "== 场景3：旁侧演练洗白烫手红台 ==",
        scenes["场景3_旁侧演练洗白"]["演练后导出摘要"],
        "",
        "== 场景4：切换弦册挪用旧安检净态 ==",
        scenes["场景4_切换弦册挪用旧净态"]["导出摘要文本"],
        "",
    ]
    txt.write_text("\n".join(lines), encoding="utf-8")
    print(f"红态样本已落盘: {out}")
    print(f"红态样本已落盘: {txt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
