"""One-shot, explicitly authorized USB ACL and read-only PCI slot inventory.

Run interactively through sudo. Does not install drivers, reset devices, bind
PCI drivers, access JTAG, or program any device. ACL expires on USB re-enumeration.
"""
import json
import os
import pathlib
import pwd
import subprocess

if os.geteuid() != 0:
    raise SystemExit("Run through interactive sudo")
username = "dingjl"
pwd.getpwnam(username)
matches = []
for device in pathlib.Path("/sys/bus/usb/devices").iterdir():
    try:
        if (device / "idVendor").read_text().strip() == "0403" and (device / "idProduct").read_text().strip() == "6010":
            matches.append(device)
    except FileNotFoundError:
        pass
if len(matches) != 1:
    raise SystemExit("Expected exactly one 0403:6010 device; no ACL changed")
device = matches[0]
bus = int((device / "busnum").read_text())
number = int((device / "devnum").read_text())
node = pathlib.Path(f"/dev/bus/usb/{bus:03d}/{number:03d}")
if node.is_symlink() or not node.is_char_device():
    raise SystemExit("Unexpected USB node; no ACL changed")
before = subprocess.check_output(["getfacl", "-p", str(node)], text=True)
subprocess.run(["setfacl", "-m", f"u:{username}:rw", str(node)], check=True)
after = subprocess.check_output(["getfacl", "-p", str(node)], text=True)
dmi = subprocess.run(["dmidecode", "-t", "9"], text=True, capture_output=True)
print(json.dumps({"usb_id": "0403:6010", "usb_sysfs": str(device.resolve()), "node": str(node),
                  "granted_user": username, "before_acl": before, "after_acl": after,
                  "dmi_slots": dmi.stdout, "dmi_exit_code": dmi.returncode,
                  "scope": "USB_NODE_ACL_AND_READ_ONLY_SLOT_INVENTORY"}, indent=2))
