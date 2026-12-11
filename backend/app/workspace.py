# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Stats:
    solve_count: int = 0
    asan_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_solve_ms: float = 0.0
    last_asan_ms: float = 0.0


@dataclass
class RoundState:
    """台面轮次：同一工况上的一次求解 + 一次安检。

    只有同属一轮（同工况、未被其他工况打断）的求解与安检，
    才允许合取成四门裁决；切换弦册（换工况）立即翻轮，
    旧轮的安检净态不得挪进新轮。
    """

    round_id: int = 0
    case_id: str | None = None
    solve: dict[str, Any] | None = None
    asan: dict[str, Any] | None = None


@dataclass
class WaveWorkspace:
    root: Path
    stats: Stats = field(default_factory=Stats)
    round: RoundState = field(default_factory=RoundState)
    _bin_normal: Path | None = None
    _bin_asan: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.data = self.root / "data-run"
        self.data.mkdir(parents=True, exist_ok=True)
        self.cpp = self.root / "cpp"
        self.build_n = self.cpp / "build-normal"
        self.build_a = self.cpp / "build-asan"

    # ---- 轮次 ----
    def _touch_round(self, case_id: str) -> RoundState:
        """同工况续轮，换工况翻轮（清空旧轮的求解/安检残留）。"""
        if self.round.case_id != case_id:
            self.round.round_id += 1
            self.round.case_id = case_id
            self.round.solve = None
            self.round.asan = None
        return self.round

    # ---- 构建 ----
    def ensure_builds(self) -> dict[str, bool]:
        ok_n = self._cmake_build(self.build_n, asan=False)
        ok_a = self._cmake_build(self.build_a, asan=True)
        self._bin_normal = self.build_n / "wavecage_run"
        self._bin_asan = self.build_a / "wavecage_run"
        return {"普通编译": ok_n, "净化编译": ok_a}

    def _cmake_build(self, build_dir: Path, asan: bool) -> bool:
        build_dir.mkdir(parents=True, exist_ok=True)
        bin_path = build_dir / "wavecage_run"
        # 源码未动则跳过重新配置与构建，避免每次请求都全量 cmake。
        if bin_path.exists():
            mtime = bin_path.stat().st_mtime
            srcs = (
                [self.cpp / "CMakeLists.txt"]
                + list((self.cpp / "src").glob("*.cpp"))
                + list((self.cpp / "apps").glob("*.cpp"))
                + list((self.cpp / "include").rglob("*.hpp"))
            )
            if all(mtime >= s.stat().st_mtime for s in srcs):
                return True
        cmake = [
            "cmake",
            "-S",
            str(self.cpp),
            "-B",
            str(build_dir),
            f"-DWAVECAGE_ASAN={'ON' if asan else 'OFF'}",
        ]
        r1 = subprocess.run(cmake, capture_output=True, text=True)
        if r1.returncode != 0:
            return False
        r2 = subprocess.run(
            ["cmake", "--build", str(build_dir), "-j"],
            capture_output=True,
            text=True,
        )
        return r2.returncode == 0 and bin_path.exists()

    def tool_status(self) -> dict[str, bool]:
        gpp = subprocess.run(["g++", "--version"], capture_output=True, text=True)
        cmake = subprocess.run(["cmake", "--version"], capture_output=True, text=True)
        built = self.ensure_builds()
        return {
            "编译器": gpp.returncode == 0,
            "构建器": cmake.returncode == 0,
            "普通二进制": built["普通编译"],
            "净化二进制": built["净化编译"],
        }

    # ---- 结果解析 ----
    def _parse_kv(self, text: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for line in text.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
        disp = out.get("位移表", "")
        samples: list[dict[str, Any]] = []
        if disp:
            vals = [float(x) for x in disp.split(",") if x != ""]
            # sample up to 24 points evenly
            n = len(vals)
            step = max(1, n // 24)
            for i in range(0, n, step):
                samples.append({"序号": i, "位移": round(vals[i], 8)})
        yes = lambda s: s == "是"
        return {
            "工况编号": out.get("工况编号", ""),
            "工况标题": out.get("工况标题", ""),
            "总通过": yes(out.get("总通过", "否")),
            "空间步": float(out.get("空间步") or 0),
            "时间步": float(out.get("时间步") or 0),
            "稳定比": float(out.get("稳定比") or 0),
            "稳定比通过": yes(out.get("稳定比通过", "否")),
            "初能量": float(out.get("初能量") or 0),
            "末能量": float(out.get("末能量") or 0),
            "能量漂移": float(out.get("能量漂移") or 0),
            "能量通过": yes(out.get("能量通过", "否")),
            "最大对照误差": float(out.get("最大对照误差") or 0),
            "二范对照误差": float(out.get("二范对照误差") or 0),
            "对照通过": yes(out.get("对照通过", "否")),
            "耗时毫秒": float(out.get("耗时毫秒") or 0),
            "耗时通过": yes(out.get("耗时通过", "否")),
            "净化编译": yes(out.get("净化编译", "否")),
            "越界写": yes(out.get("越界写", "否")),
            "格点数": int(float(out.get("格点数") or 0)),
            "摘要": out.get("摘要", ""),
            "位移抽样": samples,
            "原始退出码": None,
        }

    # ---- 子进程 ----
    def _run_bin(self, asan: bool, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        self.ensure_builds()
        bin_path = self._bin_asan if asan else self._bin_normal
        assert bin_path is not None
        env = os.environ.copy()
        if asan:
            # halt_on_error 让安检在首个错误处停下并以退出码 1 收场：
            # 安检报红是净态裁决，不算进程异常；只有真正的崩溃（信号）才计入进程异常。
            env["ASAN_OPTIONS"] = "halt_on_error=1:detect_leaks=0"
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [
                    str(bin_path),
                    "--case",
                    case_id,
                    "--format",
                    "kv",
                    "--time-limit-ms",
                    str(time_limit_ms),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=max(5.0, time_limit_ms / 1000.0 + 5.0),
            )
        except subprocess.TimeoutExpired:
            self.stats.process_faults += 1
            return {
                "总通过": False,
                "摘要": "求解超时",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "稳定比通过": False,
                "能量通过": False,
                "对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "位移抽样": [],
            }
        except OSError:
            self.stats.process_faults += 1
            return {
                "总通过": False,
                "摘要": "进程未能启动",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "稳定比通过": False,
                "能量通过": False,
                "对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "位移抽样": [],
            }

        ms = (time.perf_counter() - t0) * 1000
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        asan_hit = bool(
            re.search(r"ERROR: AddressSanitizer|AddressSanitizer:", text)
            or proc.returncode in (66, 1)
            and asan
            and "AddressSanitizer" in text
        )
        # OOB drill: asan should catch
        if asan and ("AddressSanitizer" in text or proc.returncode < 0):
            asan_hit = True

        parsed = self._parse_kv(proc.stdout or "")
        parsed["耗时毫秒"] = round(ms, 3)
        parsed["原始退出码"] = proc.returncode
        parsed["进程异常"] = proc.returncode < 0
        if parsed["进程异常"]:
            self.stats.process_faults += 1

        if asan:
            # clean means no asan report and process not aborted by asan
            clean = (not asan_hit) and proc.returncode >= 0 and "AddressSanitizer" not in text
            # for oob case, clean should be False
            if "越界写" in (proc.stdout or "") and "越界写=是" in (proc.stdout or ""):
                # if asan didn't fire (unlikely with -fsanitize), still mark unclean when oob flag set and returncode!=0
                if asan_hit or proc.returncode != 0:
                    clean = False
            parsed["安检净"] = clean
            parsed["安检说明"] = "内存安检未报非法访问" if clean else "内存安检发现异常或进程非正常结束"
            if asan_hit:
                parsed["总通过"] = False
                parsed["摘要"] = (parsed.get("摘要") or "") + "；安检红"
        else:
            parsed["安检净"] = None
            parsed["安检说明"] = "本次为普通编译，未跑净化安检"

        return parsed

    # ---- 台面动作（进轮次）----
    def solve(self, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        r = self._run_bin(False, case_id, time_limit_ms)
        self.stats.solve_count += 1
        self.stats.last_solve_ms = float(r.get("耗时毫秒") or 0)
        self._touch_round(case_id)
        self.round.solve = r
        return r

    def asan_run(self, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        r = self._run_bin(True, case_id, time_limit_ms)
        self.stats.asan_count += 1
        self.stats.last_asan_ms = float(r.get("耗时毫秒") or 0)
        self._touch_round(case_id)
        self.round.asan = r
        return r

    # ---- 演练动作（独立专场，不污染台面轮次）----
    def drill_run(
        self, case_id: str, need_asan: bool, solve_limit_ms: float, asan_limit_ms: float
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """演练在旁侧专场真跑，计数照记，但绝不改写台面轮次。

        四门汇总裁决不采信旁侧演练的产物；演练自己的门闩由本次
        专场的求解/安检当场合取（同一次演练即同一轮）。
        """
        solve_r = self._run_bin(False, case_id, solve_limit_ms)
        self.stats.solve_count += 1
        self.stats.last_solve_ms = float(solve_r.get("耗时毫秒") or 0)
        asan_r = None
        if need_asan:
            asan_r = self._run_bin(True, case_id, asan_limit_ms)
            self.stats.asan_count += 1
            self.stats.last_asan_ms = float(asan_r.get("耗时毫秒") or 0)
        self.stats.drill_count += 1
        return solve_r, asan_r


# ---- 四门同轮合取 ----
CORE_GATES = ("稳定比", "能量漂移", "对照误差", "内存安检")


def compute_gates(
    solve: dict[str, Any] | None,
    asan: dict[str, Any] | None,
    process_faults: int,
    solve_ms_limit: float,
    asan_ms_limit: float,
) -> dict[str, Any]:
    """由同一轮的求解与安检当场合取七道门。

    稳定比/能量漂移/对照误差取自本轮求解，内存安检取自本轮安检；
    求解耗时与安检耗时看本轮实测；进程异常看全局计数。
    任一核心门未跑即不算绿，更不得合取成整包通过。
    """
    solve_ms = float((solve or {}).get("耗时毫秒") or 0) if solve else None
    asan_ms = float((asan or {}).get("耗时毫秒") or 0) if asan else None
    asan_clean = (asan or {}).get("安检净") if asan else None

    gates: dict[str, Any] = {
        "稳定比": {
            "已跑": solve is not None,
            "通过": bool(solve and solve.get("稳定比通过")),
            "实际": (solve or {}).get("稳定比"),
            "说明": "稳定比须落在门内",
        },
        "能量漂移": {
            "已跑": solve is not None,
            "通过": bool(solve and solve.get("能量通过")),
            "实际": (solve or {}).get("能量漂移"),
            "说明": "能量漂移须落在门内",
        },
        "对照误差": {
            "已跑": solve is not None,
            "通过": bool(solve and solve.get("对照通过")),
            "实际": (solve or {}).get("最大对照误差"),
            "说明": "与参考解最大误差须落在门内",
        },
        "内存安检": {
            "已跑": asan is not None,
            "通过": bool(asan_clean) if asan_clean is not None else False,
            "实际": ("净" if asan_clean else "红") if asan_clean is not None else "未跑",
            "说明": "净化编译下不得非法访问",
        },
        "求解耗时": {
            "已跑": solve is not None,
            "通过": (solve_ms <= solve_ms_limit) if solve_ms is not None else False,
            "实际毫秒": round(solve_ms, 2) if solve_ms is not None else None,
            "上限毫秒": solve_ms_limit,
            "说明": "单次求解耗时",
        },
        "安检耗时": {
            "已跑": asan is not None,
            "通过": (asan_ms <= asan_ms_limit) if asan_ms is not None else False,
            "实际毫秒": round(asan_ms, 2) if asan_ms is not None else None,
            "上限毫秒": asan_ms_limit,
            "说明": "单次安检耗时",
        },
        "进程异常": {
            "已跑": True,
            "通过": process_faults == 0,
            "实际": process_faults,
            "上限": 0,
            "说明": "求解/安检不得异常退出",
        },
    }
    quad_ok = all(gates[name]["通过"] for name in CORE_GATES)
    gates["四门同轮"] = {
        "通过": quad_ok,
        "说明": "稳定比/能量漂移/对照误差/内存安检须同轮齐绿",
    }
    gates["整包通过"] = {
        "通过": bool(
            quad_ok
            and gates["求解耗时"]["通过"]
            and gates["安检耗时"]["通过"]
            and gates["进程异常"]["通过"]
        ),
        "说明": "四门同轮齐绿且耗时双过、进程异常为零，才许整包通过",
    }
    return gates


def conclusion_text(round_state: RoundState, gates: dict[str, Any], case_title: str | None) -> str:
    """台面一句话结论：与门闩同一来源，绝不单独改写。"""
    where = f"第{round_state.round_id}轮"
    what = case_title or round_state.case_id or "未选工况"
    if gates["整包通过"]["通过"]:
        return f"{where}·{what}：四门同轮齐绿，整包通过"
    missing = [n for n in CORE_GATES if not gates[n]["已跑"]]
    red = [n for n in CORE_GATES if gates[n]["已跑"] and not gates[n]["通过"]]
    parts: list[str] = []
    if red:
        parts.append("、".join(red) + "红")
    if missing:
        parts.append("、".join(missing) + "未跑")
    if not parts:
        if not gates["进程异常"]["通过"]:
            parts.append("进程异常")
        elif not (gates["求解耗时"]["通过"] and gates["安检耗时"]["通过"]):
            parts.append("耗时超限")
    detail = "；".join(parts) if parts else "门未齐"
    return f"{where}·{what}：{detail}，整包未过"
