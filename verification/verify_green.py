# -*- coding: utf-8 -*-
"""绿态验收：四门同轮合取的全流程核查（修复后的后端）。

流程：
  顺序甲（正弦安全弦）：推进求解 → 弦床 → 闸列 → 摘要 → 演练
  顺序乙（轻拨安全弦）：净化安检 → 推进求解 → 闸列 → 弦床 → 摘要 → 演练
  负例拦截：切换弦册挪用旧净态 / 跨工况安检红 / 旁侧演练洗白，一律不得整包通过
  收官：求解、安检、演练累计次数皆须高于开轮起点，进程异常保持为零

全部证据落盘为绿态样本。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:13040"
OUT_DIR = Path("/workspace/data-run/evidence")
CORE = ("稳定比", "能量漂移", "对照误差", "内存安检")

failures: list[str] = []
evidence: dict[str, object] = {}


def check(name: str, cond: bool, detail: str = "") -> None:
    mark = "过" if cond else "判败"
    line = f"[{mark}] {name}" + (f" —— {detail}" if detail else "")
    print(line, flush=True)
    if not cond:
        failures.append(name + (f"（{detail}）" if detail else ""))


def gates_of(resp: dict) -> dict:
    return resp["门闩"]


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(base_url=BASE, timeout=180.0)

    # ---------- 开轮起点 ----------
    start = client.get("/api/status").json()
    evidence["开轮起点"] = start
    check("开轮进程异常为零", start["进程异常"] == 0, f"进程异常={start['进程异常']}")
    c0 = (start["求解次数"], start["安检次数"], start["演练次数"])
    print(f"开轮起点：求解={c0[0]} 安检={c0[1]} 演练={c0[2]} 轮次={start['轮次']}", flush=True)

    # ---------- 顺序甲：推进求解 → 弦床 → 闸列 → 摘要 → 演练（正弦安全弦） ----------
    print("\n== 顺序甲 · 正弦安全弦 ==", flush=True)
    a1 = client.post("/api/solve", json={"编号": "sine_safe"}).json()
    r_a = a1["轮次"]
    g_a1 = gates_of(a1)
    evidence["甲1_求解后门闩"] = g_a1
    check("甲1 求解后三门绿", all(g_a1[n]["通过"] for n in CORE[:3]))
    check("甲1 求解后内存安检未跑", not g_a1["内存安检"]["已跑"] and not g_a1["内存安检"]["通过"])
    check("甲1 安检未跑不得整包通过", not g_a1["整包通过"]["通过"])

    a2 = client.get("/api/last").json()
    evidence["甲2_弦床与闸列"] = {"轮次": a2["轮次"], "结论": a2["结论"], "门闩": a2["门闩"]}
    check("甲2 弦床波形同轮", a2["轮次"] == r_a and bool(a2["最近求解"]["位移抽样"]),
          f"轮次={a2['轮次']} 抽样={len(a2['最近求解']['位移抽样'])}点")
    check("甲2 闸列与求解响应同轮一致", a2["门闩"] == g_a1)

    a3 = client.get("/api/export").json()
    evidence["甲3_摘要"] = a3["文本"]
    check("甲3 摘要同轮", a3["轮次"] == r_a)
    check("甲3 摘要不写整包通过", "整包通过：否" in a3["文本"] and "整包通过：是" not in a3["文本"])
    check("甲3 摘要明示安检未跑", "内存安检：未跑" in a3["文本"])

    a4 = client.post("/api/asan", json={"编号": "sine_safe"}).json()
    g_a4 = gates_of(a4)
    evidence["甲4_安检后门闩"] = g_a4
    check("甲4 安检与求解同轮", a4["轮次"] == r_a, f"求解轮={r_a} 安检轮={a4['轮次']}")
    check("甲4 四门同轮齐绿", all(g_a4[n]["通过"] for n in CORE))
    check("甲4 耗时双过", g_a4["求解耗时"]["通过"] and g_a4["安检耗时"]["通过"])
    check("甲4 整包通过", g_a4["整包通过"]["通过"])

    a5 = client.get("/api/export").json()
    a5_last = client.get("/api/last").json()
    evidence["甲5_收口摘要"] = a5["文本"]
    check("甲5 摘要写整包通过", "整包通过：是" in a5["文本"])
    check("甲5 摘要与闸列同轮同源", a5["轮次"] == r_a and a5_last["门闩"] == g_a4)
    check("甲5 结论口径一致", "整包通过" in a5_last["结论"])

    d1 = client.post("/api/drill", json={"编号": "drill_stable"}).json()
    d2 = client.post("/api/drill", json={"编号": "drill_compare"}).json()
    evidence["甲6_演练"] = {"稳定比收口": d1["演练通过"], "对照合取": d2["演练通过"],
                          "稳定比收口门闩": d1["门闩"], "对照合取门闩": d2["门闩"]}
    check("甲6 稳定比收口演练通过", d1["演练通过"] is True)
    check("甲6 对照合取演练通过", d2["演练通过"] is True)
    check("甲6 演练门闩内存安检未跑不借净", not d1["门闩"]["内存安检"]["已跑"])

    a7 = client.get("/api/last").json()
    evidence["甲7_演练后台面"] = {"轮次": a7["轮次"], "结论": a7["结论"]}
    check("甲7 旁侧演练不掀台面轮次", a7["轮次"] == r_a, f"台面轮次={a7['轮次']}")
    check("甲7 台面仍四门齐绿", all(a7["门闩"][n]["通过"] for n in CORE))

    # ---------- 顺序乙：净化安检 → 推进求解 → 闸列 → 弦床 → 摘要 → 演练（轻拨安全弦） ----------
    print("\n== 顺序乙 · 轻拨安全弦 ==", flush=True)
    b1 = client.post("/api/asan", json={"编号": "pluck_safe"}).json()
    r_b = b1["轮次"]
    g_b1 = gates_of(b1)
    evidence["乙1_先安检门闩"] = g_b1
    check("乙1 换工况翻轮", r_b != r_a, f"甲轮={r_a} 乙轮={r_b}")
    check("乙1 安检先行净态", g_b1["内存安检"]["通过"])
    check("乙1 求解侧未跑", all(not g_b1[n]["已跑"] for n in CORE[:3]))
    check("乙1 单灯绿不算整包通过", not g_b1["整包通过"]["通过"])

    b2 = client.post("/api/solve", json={"编号": "pluck_safe"}).json()
    g_b2 = gates_of(b2)
    evidence["乙2_后求解门闩"] = g_b2
    check("乙2 求解与安检同轮", b2["轮次"] == r_b, f"安检轮={r_b} 求解轮={b2['轮次']}")
    check("乙2 四门同轮齐绿", all(g_b2[n]["通过"] for n in CORE))
    check("乙2 整包通过", g_b2["整包通过"]["通过"])

    b3_last = client.get("/api/last").json()
    b3 = client.get("/api/export").json()
    evidence["乙3_弦床摘要"] = {"结论": b3_last["结论"], "摘要": b3["文本"]}
    check("乙3 弦床波形同轮", b3_last["轮次"] == r_b and b3_last["最近求解"]["工况编号"] == "pluck_safe")
    check("乙3 摘要写整包通过", "整包通过：是" in b3["文本"])
    check("乙3 闸列摘要同轮一致", b3["轮次"] == r_b and b3_last["门闩"] == g_b2)

    d3 = client.post("/api/drill", json={"编号": "drill_energy"}).json()
    d4 = client.post("/api/drill", json={"编号": "drill_asan_clean"}).json()
    evidence["乙4_演练"] = {"能量漂移门": d3["演练通过"], "安检净跑": d4["演练通过"],
                          "安检净跑门闩": d4["门闩"]}
    check("乙4 能量漂移门演练通过", d3["演练通过"] is True)
    check("乙4 安检净跑演练通过", d4["演练通过"] is True)
    check("乙4 安检净跑演练四门真绿", all(d4["门闩"][n]["通过"] for n in CORE))

    b5 = client.get("/api/last").json()
    evidence["乙5_演练后台面"] = {"轮次": b5["轮次"], "结论": b5["结论"]}
    check("乙5 旁侧演练不掀台面", b5["轮次"] == r_b and all(b5["门闩"][n]["通过"] for n in CORE))

    # ---------- 负例拦截 ----------
    print("\n== 负例拦截 ==", flush=True)
    c1 = client.post("/api/solve", json={"编号": "sine_safe"}).json()
    g_c1 = gates_of(c1)
    evidence["丙1_切换弦册"] = g_c1
    check("丙1 切换弦册翻轮", c1["轮次"] != r_b)
    check("丙1 旧安检净态不得挪用", not g_c1["内存安检"]["已跑"] and not g_c1["整包通过"]["通过"])
    c1x = client.get("/api/export").json()
    check("丙1 摘要同步不写整包通过", "整包通过：否" in c1x["文本"])

    c2 = client.post("/api/asan", json={"编号": "oob_drill"}).json()
    g_c2 = gates_of(c2)
    evidence["丙2_越界安检红"] = g_c2
    check("丙2 越界演练安检红", g_c2["内存安检"]["已跑"] and not g_c2["内存安检"]["通过"])
    check("丙2 安检红不得整包通过", not g_c2["整包通过"]["通过"])
    check("丙2 安检报红不算进程异常", g_c2["进程异常"]["通过"])

    c3s = client.post("/api/solve", json={"编号": "cfl_hot"}).json()
    r_c3 = c3s["轮次"]
    g_c3s = gates_of(c3s)
    check("丙3 烫手稳定比红", not g_c3s["稳定比"]["通过"])
    client.post("/api/drill", json={"编号": "drill_asan_clean"})
    c3 = client.get("/api/last").json()
    c3x = client.get("/api/export").json()
    evidence["丙3_旁侧演练洗白未遂"] = {"门闩": c3["门闩"], "摘要": c3x["文本"]}
    check("丙3 台面轮次不被演练掀动", c3["轮次"] == r_c3)
    check("丙3 台面稳定比仍红", not c3["门闩"]["稳定比"]["通过"])
    check("丙3 旁侧净跑洗不白台面", not c3["门闩"]["内存安检"]["已跑"] and not c3["门闩"]["整包通过"]["通过"])
    check("丙3 摘要仍写整包未过", "整包通过：否" in c3x["文本"])

    c4s = client.post("/api/solve", json={"编号": "sine_safe"}).json()
    c4a = client.post("/api/asan", json={"编号": "sine_safe"}).json()
    g_c4 = gates_of(c4a)
    evidence["丙4_重新收口"] = g_c4
    check("丙4 重新同轮收口", c4s["轮次"] == c4a["轮次"] and all(g_c4[n]["通过"] for n in CORE))
    check("丙4 整包通过", g_c4["整包通过"]["通过"])

    # ---------- 收官 ----------
    print("\n== 收官 ==", flush=True)
    end = client.get("/api/status").json()
    evidence["收官状态"] = end
    c1_ = (end["求解次数"], end["安检次数"], end["演练次数"])
    print(f"收官读数：求解={c1_[0]} 安检={c1_[1]} 演练={c1_[2]} 轮次={end['轮次']}", flush=True)
    check("收官求解次数高于开轮", c1_[0] > c0[0], f"{c0[0]}→{c1_[0]}")
    check("收官安检次数高于开轮", c1_[1] > c0[1], f"{c0[1]}→{c1_[1]}")
    check("收官演练次数高于开轮", c1_[2] > c0[2], f"{c0[2]}→{c1_[2]}")
    check("收官进程异常保持为零", end["进程异常"] == 0)

    final_export = client.get("/api/export").json()
    evidence["收官摘要"] = final_export["文本"]
    check("收官摘要整包通过", "整包通过：是" in final_export["文本"])

    # ---------- 落盘绿态样本 ----------
    ts = datetime.now(timezone.utc).astimezone()
    sample = {
        "样本类型": "绿态样本",
        "样本说明": "四门同轮齐绿的真实收口现场（修复后后端实测）",
        "落盘时刻": ts.isoformat(),
        "落盘时刻Unix": ts.timestamp(),
        "核查结论": "全过" if not failures else "有判败",
        "判败项": failures,
        "证据": evidence,
    }
    stamp = ts.strftime("%Y%m%dT%H%M%S")
    out = OUT_DIR / f"绿态样本-{stamp}.json"
    out.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
    txt = OUT_DIR / f"绿态样本-{stamp}.txt"
    lines = [
        f"绿态样本 · 四门同轮齐绿 · 落盘时刻 {ts.isoformat()}",
        f"核查结论：{'全过' if not failures else '有判败：' + '、'.join(failures)}",
        "",
        "== 顺序甲收口摘要（正弦安全弦）==",
        evidence["甲5_收口摘要"],
        "",
        "== 顺序乙收口摘要（轻拨安全弦）==",
        evidence["乙3_弦床摘要"]["摘要"],
        "",
        "== 收官摘要 ==",
        evidence["收官摘要"],
        "",
    ]
    txt.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n绿态样本已落盘: {out}", flush=True)
    print(f"绿态样本已落盘: {txt}", flush=True)

    if failures:
        print(f"\n判败 {len(failures)} 项：", flush=True)
        for f in failures:
            print(f"  - {f}", flush=True)
        return 1
    print("\n全部核查通过。", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
