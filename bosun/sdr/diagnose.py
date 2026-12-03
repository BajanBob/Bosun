"""Explain, in plain words, why an RTL-SDR dongle is or is not showing up."""
from __future__ import annotations

import subprocess
import sys

# Realtek RTL2832U based dongles (RTL-SDR Blog, Nooelec NESDR, generic sticks).
RTL_IDS = ("VID_0BDA&PID_2838", "VID_0BDA&PID_2832")


def _library() -> tuple[int | None, str]:
    try:
        from rtlsdr.librtlsdr import librtlsdr as lib
    except Exception as exc:  # package missing or native library failed to load
        return None, f"the RTL-SDR library did not load ({exc})"
    try:
        return int(lib.rtlsdr_get_device_count()), ""
    except Exception as exc:
        return None, f"the RTL-SDR library failed ({exc})"


def _windows_usb() -> list[tuple[str, str]]:
    """(name, driver service) of plugged-in RTL2832U devices, via PowerShell."""
    if sys.platform != "win32":
        return []
    flt = " -or ".join(f"$_.InstanceId -like '*{i}*'" for i in RTL_IDS)
    cmd = ("Get-PnpDevice -PresentOnly | Where-Object { " + flt + " } | "
           "ForEach-Object { $_.FriendlyName + '|' + $_.Service }")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        if "|" in line:
            name, _, service = line.strip().partition("|")
            rows.append((name.strip(), service.strip()))
    return rows


def rtl_diagnosis() -> tuple[int, str]:
    """(number of usable dongles, explanation for the user)."""
    count, err = _library()
    usb = _windows_usb()
    if count:
        return count, f"{count} RTL-SDR dongle(s) ready."
    if usb:
        name, service = usb[0]
        if service.lower() != "winusb":
            return 0, (f"An RTL-SDR is plugged in ({name}) but it is using the "
                       f"'{service or 'Windows TV'}' driver. Run Zadig once: Options > List "
                       "All Devices, pick 'Bulk-In, Interface (Interface 0)', choose WinUSB "
                       "and press Replace Driver. Then unplug, replug and press Look again.")
        if err:
            return 0, f"An RTL-SDR is plugged in with the WinUSB driver, but {err}."
        return 0, ("An RTL-SDR is plugged in with WinUSB but did not open. Unplug it, "
                   "plug it into another USB port and press Look again.")
    if err:
        return 0, f"No RTL-SDR found, and {err}."
    if sys.platform == "win32":
        return 0, ("No RTL-SDR dongle is plugged in (Windows does not see one). Plug it "
                   "in, wait a few seconds and press Look again.")
    return 0, ("No RTL-SDR dongle found. Plug it in; on Linux, if it still does not show, "
               "unplug and replug after installing (udev rules), and make sure the "
               "dvb_usb_rtl28xxu TV driver is not holding it.")
