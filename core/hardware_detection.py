"""Detecção de hardware e Windows — SOMENTE LEITURA.

Nada aqui altera o sistema. Qualquer dado ausente vira None e é exibido
como "Não disponível" via show(). No Windows usa PowerShell + CIM (sem
dependências extras); em outros sistemas usa psutil//proc só para
desenvolvimento e testes.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from typing import Any, Callable, Optional

NA = "Não disponível"
Runner = Callable[[str], str]

DDR_TYPES = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5"}


def show(value: Any) -> str:
    """Texto para a interface: None/vazio -> 'Não disponível'."""
    return NA if value in (None, "", []) else str(value)


def powershell_runner(script: str) -> str:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return out.stdout


def _cim(runner: Runner, script: str) -> list[dict]:
    """Executa script que termina em ConvertTo-Json; devolve sempre lista."""
    try:
        raw = runner(script).strip()
        if not raw:
            return []
        data = json.loads(raw)
    except Exception:
        return []
    return data if isinstance(data, list) else [data]


def _vendor(text: Optional[str]) -> Optional[str]:
    t = (text or "").lower()
    for key, name in (("nvidia", "NVIDIA"), ("geforce", "NVIDIA"),
                      ("radeon", "AMD"), ("advanced micro", "AMD"), ("amd", "AMD"),
                      ("intel", "Intel")):
        if key in t:
            return name
    return None


def detect_cpu(runner: Runner, is_windows: bool) -> dict:
    cpu: dict[str, Any] = dict.fromkeys(
        ("vendor", "name", "cores", "threads", "base_mhz", "current_mhz",
         "l2_kb", "l3_kb", "architecture", "temperature_c"))
    if is_windows:
        rows = _cim(runner, "Get-CimInstance Win32_Processor | Select-Object Name,"
                    "Manufacturer,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,"
                    "CurrentClockSpeed,L2CacheSize,L3CacheSize,Architecture | ConvertTo-Json")
        if rows:
            r = rows[0]
            arch = {0: "x86", 5: "ARM", 9: "x64", 12: "ARM64"}.get(r.get("Architecture"))
            cpu.update(name=(r.get("Name") or "").strip() or None,
                       vendor=_vendor(r.get("Manufacturer")) or r.get("Manufacturer"),
                       cores=r.get("NumberOfCores"), threads=r.get("NumberOfLogicalProcessors"),
                       base_mhz=r.get("MaxClockSpeed"), current_mhz=r.get("CurrentClockSpeed"),
                       l2_kb=r.get("L2CacheSize") or None, l3_kb=r.get("L3CacheSize") or None,
                       architecture=arch)
    else:
        try:
            import psutil
            cpu["cores"] = psutil.cpu_count(logical=False)
            cpu["threads"] = psutil.cpu_count(logical=True)
            f = psutil.cpu_freq()
            if f:
                cpu["current_mhz"] = int(f.current)
                cpu["base_mhz"] = int(f.max) or None
        except Exception:
            pass
        cpu["architecture"] = platform.machine() or None
        try:
            with open("/proc/cpuinfo") as fh:
                for line in fh:
                    if line.startswith("model name"):
                        cpu["name"] = line.split(":", 1)[1].strip()
                        break
        except OSError:
            pass
        cpu["vendor"] = _vendor(cpu["name"])
    return cpu


def detect_gpus(runner: Runner, is_windows: bool) -> list[dict]:
    """AdapterRAM do WMI é uint32 e satura em ~4 GB, então para placas de
    4 GB+ ele é pouco confiável. Tentamos antes o valor de 64 bits do
    registro (HardwareInformation.qwMemorySize)."""
    if not is_windows:
        return []
    rows = _cim(runner, "Get-CimInstance Win32_VideoController | Select-Object Name,"
                "AdapterCompatibility,AdapterRAM,DriverVersion | ConvertTo-Json")
    reg = _cim(runner,
               "Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\"
               "{4d36e968-e325-11cd-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
               "Select-Object DriverDesc,'HardwareInformation.qwMemorySize' | ConvertTo-Json")
    reg_vram = {}
    for r in reg:
        q = r.get("HardwareInformation.qwMemorySize")
        if r.get("DriverDesc") and isinstance(q, int) and q > 0:
            reg_vram[r["DriverDesc"]] = q
    gpus = []
    for r in rows:
        name = (r.get("Name") or "").strip() or None
        vram_b, source = None, None
        if name in reg_vram:
            vram_b, source = reg_vram[name], "registro (64 bits)"
        elif r.get("AdapterRAM"):
            vram_b, source = r["AdapterRAM"], "WMI AdapterRAM (limitado a 4 GB)"
        gpus.append({
            "name": name,
            "vendor": _vendor(r.get("AdapterCompatibility")) or _vendor(name),
            "vram_mb": round(vram_b / 1048576) if vram_b else None,
            "vram_source": source,
            "driver_version": r.get("DriverVersion"),
            "usage_percent": None, "temperature_c": None,  # exigem NVML/ADL (pendente)
        })
    return gpus


def detect_ram(runner: Runner, is_windows: bool) -> dict:
    ram: dict[str, Any] = dict.fromkeys(
        ("total_gb", "available_gb", "used_percent", "type", "speed_mhz", "modules"))
    try:
        import psutil
        vm = psutil.virtual_memory()
        ram.update(total_gb=round(vm.total / 2**30, 1),
                   available_gb=round(vm.available / 2**30, 1),
                   used_percent=vm.percent)
    except Exception:
        pass
    if is_windows:
        rows = _cim(runner, "Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,"
                    "Speed,ConfiguredClockSpeed,SMBIOSMemoryType | ConvertTo-Json")
        if rows:
            ram["modules"] = len(rows)
            ram["type"] = DDR_TYPES.get(rows[0].get("SMBIOSMemoryType"))
            ram["speed_mhz"] = rows[0].get("ConfiguredClockSpeed") or rows[0].get("Speed")
    return ram


def detect_board(runner: Runner, is_windows: bool) -> dict:
    b: dict[str, Any] = dict.fromkeys(("vendor", "model", "bios_version", "boot_mode", "chipset"))
    if not is_windows:
        return b
    bb = _cim(runner, "Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product | ConvertTo-Json")
    bios = _cim(runner, "Get-CimInstance Win32_BIOS | Select-Object SMBIOSBIOSVersion | ConvertTo-Json")
    fw = _cim(runner, "Get-ComputerInfo -Property BiosFirmwareType | ConvertTo-Json")
    if bb:
        b["vendor"], b["model"] = bb[0].get("Manufacturer"), bb[0].get("Product")
    if bios:
        b["bios_version"] = bios[0].get("SMBIOSBIOSVersion")
    if fw:
        b["boot_mode"] = str(fw[0].get("BiosFirmwareType") or "") or None
    return b  # chipset: sem fonte confiável via CIM -> permanece None


def detect_storage(runner: Runner, is_windows: bool) -> dict:
    disks: list[dict] = []
    if is_windows:
        rows = _cim(runner, "Get-PhysicalDisk | Select-Object FriendlyName,MediaType,BusType,"
                    "Size,HealthStatus | ConvertTo-Json")
        for r in rows:
            bus, media = str(r.get("BusType") or ""), str(r.get("MediaType") or "")
            if bus.upper() == "NVME":
                kind = "nvme"
            elif media.upper() == "SSD":
                kind = "ssd"
            elif media.upper() == "HDD":
                kind = "hdd"
            else:
                kind = None  # 'Unspecified' -> não adivinhamos
            disks.append({"name": r.get("FriendlyName"), "kind": kind,
                          "size_gb": round(r["Size"] / 1e9) if r.get("Size") else None,
                          "health": r.get("HealthStatus")})
    usage = None
    try:
        import psutil
        drive = (os.environ.get("SystemDrive", "C:") + "\\") if is_windows else "/"
        u = psutil.disk_usage(drive)
        usage = {"system_drive": drive, "total_gb": round(u.total / 2**30, 1),
                 "free_gb": round(u.free / 2**30, 1)}
    except Exception:
        pass
    return {"disks": disks, "system_volume": usage}


def detect_os(runner: Runner, is_windows: bool) -> dict:
    o: dict[str, Any] = {"name": platform.system() or None, "version": None, "build": None,
                         "architecture": platform.machine() or None, "is_windows": is_windows}
    if is_windows:
        rows = _cim(runner, "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,"
                    "Version,BuildNumber,OSArchitecture | ConvertTo-Json")
        if rows:
            r = rows[0]
            o.update(name=r.get("Caption"), version=r.get("Version"),
                     build=int(r["BuildNumber"]) if r.get("BuildNumber") else None,
                     architecture=r.get("OSArchitecture"))
    return o


def collect_snapshot(runner: Optional[Runner] = None, is_windows: Optional[bool] = None) -> dict:
    is_windows = sys.platform == "win32" if is_windows is None else is_windows
    runner = runner or powershell_runner
    return {
        "cpu": detect_cpu(runner, is_windows),
        "gpus": detect_gpus(runner, is_windows),
        "ram": detect_ram(runner, is_windows),
        "board": detect_board(runner, is_windows),
        "storage": detect_storage(runner, is_windows),
        "os": detect_os(runner, is_windows),
        "temperatures": {"cpu_c": None, "gpu_c": None},  # PENDENTE: sensores (Etapa 6)
    }
