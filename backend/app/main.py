# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import CASES, DRILLS
from .workspace import CORE_GATES, WaveWorkspace, compute_gates, conclusion_text

ROOT = Path(
    os.environ.get("弦笼目录")
    or os.environ.get("WAVECAGE_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SOLVE_MS_LIMIT = float(os.environ.get("求解耗时上限毫秒") or 15000)
ASAN_MS_LIMIT = float(os.environ.get("安检耗时上限毫秒") or 30000)

app = FastAPI(title="弦笼")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = WaveWorkspace(ROOT)


class CaseBody(BaseModel):
    编号: str = Field(min_length=1)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


def _case_title(case_id: str | None) -> str | None:
    for c in CASES:
        if c["编号"] == case_id:
            return c["标题"]
    return None


def _round_gates() -> dict[str, Any]:
    """台面门闩：只取当前轮次的求解与安检当场合取，不跨轮拼凑。"""
    return compute_gates(ws.round.solve, ws.round.asan, ws.stats.process_faults, SOLVE_MS_LIMIT, ASAN_MS_LIMIT)


def _shift() -> dict[str, int]:
    return {
        "求解次数": ws.stats.solve_count,
        "安检次数": ws.stats.asan_count,
        "演练次数": ws.stats.drill_count,
    }


def _fmt_gate_line(name: str, gate: dict[str, Any], value: Any) -> str:
    if not gate["已跑"]:
        return f"{name}：未跑"
    mark = "过" if gate["通过"] else "红"
    return f"{name}：{value}（{mark}）"


def _summary_lines() -> list[str]:
    """弦况摘要：与台面门闩同一轮次、同一来源。

    任一核心门亮红或未跑，整包通过一律是否；
    求解耗时与安检耗时须当轮双过，进程异常须为零。
    """
    g = _round_gates()
    r = ws.round
    s = r.solve or {}
    title = _case_title(r.case_id) or "（尚未求解）"
    asan_gate = g["内存安检"]
    if not asan_gate["已跑"]:
        asan_line = "内存安检：未跑"
    else:
        asan_line = f"内存安检：{asan_gate['实际']}（{'过' if asan_gate['通过'] else '未过'}）"
    lines = [
        "弦况摘要",
        f"轮次：第{r.round_id}轮",
        f"工况：{title}（{r.case_id or '无'}）",
        _fmt_gate_line("稳定比", g["稳定比"], s.get("稳定比")),
        _fmt_gate_line("能量漂移", g["能量漂移"], s.get("能量漂移")),
        _fmt_gate_line("最大对照误差", g["对照误差"], s.get("最大对照误差")),
        asan_line,
        (
            f"求解耗时：{g['求解耗时']['实际毫秒']} ms（上限 {g['求解耗时']['上限毫秒']} ms，"
            + ("过" if g["求解耗时"]["通过"] else "红") + "）"
            if g["求解耗时"]["已跑"]
            else "求解耗时：未跑"
        ),
        (
            f"安检耗时：{g['安检耗时']['实际毫秒']} ms（上限 {g['安检耗时']['上限毫秒']} ms，"
            + ("过" if g["安检耗时"]["通过"] else "红") + "）"
            if g["安检耗时"]["已跑"]
            else "安检耗时：未跑"
        ),
        f"进程异常：{g['进程异常']['实际']}（{'过' if g['进程异常']['通过'] else '红'}）",
        f"四门同轮：{'齐' if g['四门同轮']['通过'] else '未齐'}",
        f"整包通过：{'是' if g['整包通过']['通过'] else '否'}",
        f"求解器自评：{s.get('摘要') or '（本轮尚未求解）'}",
        f"求解次数：{ws.stats.solve_count}；安检次数：{ws.stats.asan_count}；演练次数：{ws.stats.drill_count}",
    ]
    return lines


@app.on_event("startup")
def _startup() -> None:
    ws.ensure_builds()


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "弦笼"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    return {
        "求解次数": ws.stats.solve_count,
        "安检次数": ws.stats.asan_count,
        "演练次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "轮次": ws.round.round_id,
        "当前工况": ws.round.case_id,
        "工况数": len(CASES),
        "编译器就绪": tools["编译器"],
        "构建器就绪": tools["构建器"],
        "普通二进制就绪": tools["普通二进制"],
        "净化二进制就绪": tools["净化二进制"],
        "说明": "弦笼实验台运行中。左侧弦册选工况，中间弦床看轮廓，右侧闸列看裁决，底栏跑演练与摘要。",
    }


@app.get("/api/catalog")
def catalog():
    return {"工况": CASES, "演练": DRILLS}


@app.post("/api/solve")
def solve(body: CaseBody):
    ids = {c["编号"] for c in CASES}
    if body.编号 not in ids:
        raise HTTPException(400, "未知工况")
    r = ws.solve(body.编号, SOLVE_MS_LIMIT)
    return {
        "结果": r,
        "轮次": ws.round.round_id,
        "门闩": _round_gates(),
        "班次": _shift(),
    }


@app.post("/api/asan")
def asan(body: CaseBody):
    ids = {c["编号"] for c in CASES}
    if body.编号 not in ids:
        raise HTTPException(400, "未知工况")
    r = ws.asan_run(body.编号, ASAN_MS_LIMIT)
    return {
        "结果": r,
        "轮次": ws.round.round_id,
        "门闩": _round_gates(),
        "班次": _shift(),
    }


@app.post("/api/drill")
def drill(body: DrillBody):
    d = next((x for x in DRILLS if x["编号"] == body.编号), None)
    if not d:
        raise HTTPException(400, "未知演练")
    case_id = d["工况"]
    # 演练在旁侧专场真跑：计数照记，但不改写台面轮次；
    # 演练门闩由本场求解/安检当场合取，安检未跑的场次不得借旧净态。
    solve_r, asan_r = ws.drill_run(case_id, bool(d.get("要安检")), SOLVE_MS_LIMIT, ASAN_MS_LIMIT)

    checks = []
    if "期望总通过" in d:
        checks.append(("总通过", bool(solve_r.get("总通过")) == bool(d["期望总通过"])))
    if d.get("期望稳定比红"):
        checks.append(("稳定比红", not bool(solve_r.get("稳定比通过"))))
    if "期望安检净" in d and asan_r is not None:
        checks.append(("安检净", bool(asan_r.get("安检净")) == bool(d["期望安检净"])))
    passed = all(ok for _, ok in checks) if checks else bool(solve_r.get("总通过"))

    return {
        "演练": d,
        "求解": solve_r,
        "安检": asan_r,
        "核对": [{"项": k, "通过": v} for k, v in checks],
        "演练通过": passed,
        "门闩": compute_gates(solve_r, asan_r, ws.stats.process_faults, SOLVE_MS_LIMIT, ASAN_MS_LIMIT),
        "台面轮次": ws.round.round_id,
        "班次": _shift(),
    }


@app.get("/api/last")
def last():
    gates = _round_gates()
    return {
        "轮次": ws.round.round_id,
        "工况": ws.round.case_id,
        "最近求解": ws.round.solve,
        "最近安检": ws.round.asan,
        "门闩": gates,
        "结论": conclusion_text(ws.round, gates, _case_title(ws.round.case_id)),
    }


@app.get("/api/export")
def export():
    lines = _summary_lines()
    return {"文本": "\n".join(lines), "行": lines, "轮次": ws.round.round_id}
