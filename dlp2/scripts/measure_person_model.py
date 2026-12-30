"""Measure local installed model bytes and process RSS before/after loading."""

import ctypes
import importlib.util
import os
import sys
from pathlib import Path


def rss_bytes() -> int:
    if sys.platform == "win32":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                *[(name, ctypes.c_size_t) for name in (
                    "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                    "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                    "PagefileUsage", "PeakPagefileUsage",
                )],
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise OSError("memory measurement failed")
        return int(counters.WorkingSetSize)
    if sys.platform.startswith("linux"):
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    raise OSError("RSS measurement is supported on Windows and Linux")


def main() -> None:
    import spacy

    spec = importlib.util.find_spec("ru_core_news_sm")
    if spec is None or spec.origin is None:
        raise SystemExit("Local model not installed")
    root = Path(spec.origin).parent
    size = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    before = rss_bytes()
    model = spacy.load("ru_core_news_sm")
    after = rss_bytes()
    with model.memory_zone():
        model("Проверка готовности")
    print(f"installed_package_bytes={size}")
    print(f"rss_after_spacy_import_bytes={before}")
    print(f"rss_after_model_load_bytes={after}")
    print(f"rss_load_delta_bytes={after - before}")


if __name__ == "__main__":
    main()
