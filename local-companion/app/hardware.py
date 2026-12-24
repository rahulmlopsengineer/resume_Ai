"""Local Windows/Linux/macOS hardware detection for the Local Companion."""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
from typing import Any


def _memory_snapshot() -> tuple[int | None, int | None]:
    if os.name == "nt":
        try:
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            value = MemoryStatus()
            value.dwLength = ctypes.sizeof(value)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
                return int(value.ullTotalPhys), int(value.ullAvailPhys)
        except (AttributeError, OSError):
            pass
    try:
        import psutil

        mem = psutil.virtual_memory()
        return int(mem.total), int(mem.available)
    except Exception:
        return None, None


def _cpu_name() -> str | None:
    if os.name == "nt":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            )
            with key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            if isinstance(value, str) and value.strip():
                return value.strip()
        except OSError:
            pass
    return os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or None


def model_store_disk_usage() -> tuple[int | None, int | None]:
    target = os.environ.get("OLLAMA_MODELS") or os.path.join(
        os.path.expanduser("~"), ".ollama", "models"
    )
    while target and not os.path.exists(target):
        parent = os.path.dirname(target)
        if parent == target:
            break
        target = parent
    try:
        usage = shutil.disk_usage(target or os.getcwd())
        return int(usage.free), int(usage.total)
    except OSError:
        return None, None


def detect_hardware(ollama_status: str = "unknown", ollama_version: str | None = None) -> dict[str, Any]:
    ram_total, ram_available = _memory_snapshot()
    disk_free, disk_total = model_store_disk_usage()
    cpu_percent = None
    try:
        import psutil

        cpu_percent = float(psutil.cpu_percent(interval=0.05))
    except Exception:
        pass

    gpu_name = gpu_driver = cuda_version = None
    vram_total = vram_used = gpu_util = None
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            result = subprocess.run(
                [
                    nvidia_smi,
                    "--query-gpu=name,driver_version,memory.total,memory.used,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                fields = [p.strip() for p in result.stdout.splitlines()[0].split(",")]
                gpu_name, gpu_driver = fields[0], fields[1]
                vram_total, vram_used = (int(fields[i]) * 1024 * 1024 for i in (2, 3))
                gpu_util = float(fields[4])
                header = subprocess.run(
                    [nvidia_smi], capture_output=True, text=True, timeout=2, check=False
                ).stdout
                cuda_match = re.search(r"CUDA (?:UMD )?Version:\s*([\d.]+)", header)
                cuda_version = cuda_match.group(1) if cuda_match else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass

    return {
        "os_name": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "architecture": platform.machine(),
        "cpu_name": _cpu_name(),
        "cpu_cores": os.cpu_count(),
        "cpu_usage_percent": cpu_percent,
        "ram_total_bytes": ram_total,
        "ram_available_bytes": ram_available,
        "disk_total_bytes": disk_total,
        "disk_available_bytes": disk_free,
        "ollama_model_store_available_bytes": disk_free,
        "gpu_name": gpu_name,
        "gpu_driver_version": gpu_driver,
        "cuda_version": cuda_version,
        "vram_total_bytes": vram_total,
        "vram_used_bytes": vram_used,
        "vram_available_bytes": (
            max(vram_total - vram_used, 0)
            if vram_total is not None and vram_used is not None
            else None
        ),
        "gpu_usage_percent": gpu_util,
        "ollama_status": ollama_status,
        "ollama_version": ollama_version,
        "detected_vs_estimated_note": "Hardware fields above are detected from the local OS and nvidia-smi; model RAM requirements are catalog estimates.",
    }


def evaluate_model_compatibility(model: dict[str, Any], hardware: dict[str, Any]) -> tuple[str, str]:
    min_ram = model.get("minimum_ram_bytes")
    ram_total = hardware.get("ram_total_bytes")
    ram_avail = hardware.get("ram_available_bytes")
    size_bytes = model.get("size_bytes")
    disk_free = hardware.get("disk_available_bytes")
    ollama_status = hardware.get("ollama_status")

    if ollama_status not in {"healthy", "running"}:
        return "not_recommended", "Local Ollama service is not running."
    if size_bytes and disk_free is not None and disk_free < int(size_bytes * 1.2):
        return "not_recommended", "Insufficient free disk space (needs catalog size + 20% headroom)."
    if min_ram is None or ram_total is None:
        return "insufficient_information", "Hardware or model RAM requirement metadata is unavailable."
    if ram_total < min_ram:
        return "not_recommended", "Total system RAM is below the estimated minimum requirement."
    if ram_avail is not None and ram_avail < min_ram:
        return "compatible_with_limitations", "Total RAM meets the estimate, but currently free RAM is tight."
    return "compatible", "System RAM and available storage meet estimated requirements."
