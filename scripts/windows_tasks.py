"""Small Task Scheduler adapter; tasks run as the signed-in, non-elevated user."""

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path


def command(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["schtasks.exe", *args], check=check, capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def export_task(name: str) -> bytes | None:
    result = command("/Query", "/TN", name, "/XML", check=False)
    return result.stdout if result.returncode == 0 else None


def register_task(name: str, xml_path: Path) -> None:
    result = command("/Create", "/TN", name, "/XML", str(xml_path), "/F", check=False)
    if result.returncode:
        raise RuntimeError(f"Cannot register task {name}: {result.stderr.decode(errors='replace')}")


def start_task(name: str) -> None:
    command("/Run", "/TN", name)


def stop_task(name: str) -> None:
    command("/End", "/TN", name, check=False)


def task_xml(executable: Path, arguments: str, working_directory: Path, user_sid: str) -> bytes:
    root = ET.Element("Task", {"version": "1.2", "xmlns": "http://schemas.microsoft.com/windows/2004/02/mit/task"})
    info = ET.SubElement(root, "RegistrationInfo")
    ET.SubElement(info, "Description").text = "WL814 FastAPI CI/CD: start at user sign-in and restart on failure."
    triggers = ET.SubElement(root, "Triggers")
    logon = ET.SubElement(triggers, "LogonTrigger")
    ET.SubElement(logon, "Enabled").text = "true"
    ET.SubElement(logon, "UserId").text = user_sid
    principal = ET.SubElement(ET.SubElement(root, "Principals"), "Principal", {"id": "Author"})
    for key, value in {"UserId": user_sid, "LogonType": "InteractiveToken", "RunLevel": "LeastPrivilege"}.items():
        ET.SubElement(principal, key).text = value
    settings = ET.SubElement(root, "Settings")
    for key, value in {
        "MultipleInstancesPolicy": "IgnoreNew", "DisallowStartIfOnBatteries": "false",
        "StopIfGoingOnBatteries": "false", "AllowHardTerminate": "true",
        "StartWhenAvailable": "true", "AllowStartOnDemand": "true", "Enabled": "true",
        "Hidden": "true", "ExecutionTimeLimit": "PT0S",
    }.items():
        ET.SubElement(settings, key).text = value
    restart = ET.SubElement(settings, "RestartOnFailure")
    ET.SubElement(restart, "Interval").text = "PT1M"
    ET.SubElement(restart, "Count").text = "999"
    action = ET.SubElement(ET.SubElement(root, "Actions", {"Context": "Author"}), "Exec")
    ET.SubElement(action, "Command").text = str(executable)
    ET.SubElement(action, "Arguments").text = arguments
    ET.SubElement(action, "WorkingDirectory").text = str(working_directory)
    return ET.tostring(root, encoding="utf-16", xml_declaration=True)
