"""Read existing authorized preflight artifacts; exports no USB serial or MAC."""
import datetime
import hashlib
import json
import pathlib
import re
import subprocess

base = pathlib.Path('/home/dingjl/apertureforge/build/cx-board-preflight-20261209-01')
repo = pathlib.Path('/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01')
admin = json.loads((base / 'admin-result.json').read_text())
log = (base / 'jtag.stdout.txt').read_text()
properties = (base / 'device_properties.txt').read_text()
devices = []
for address, slot, role in [('0000:17:00.0', 9, 'Ethernet'), ('0000:e3:00.0', 10, 'InfiniBand'), ('0000:04:00.0', None, 'Broadcom 10G port 0'), ('0000:04:00.1', None, 'Broadcom 10G port 1')]:
    p = pathlib.Path('/sys/bus/pci/devices') / address
    devices.append({'pci': address, 'slot': slot, 'role': role,
                    'description': subprocess.check_output(['lspci', '-Dnn', '-s', address], text=True).strip(),
                    'driver': (p / 'driver').resolve().name if (p / 'driver').exists() else None,
                    'interfaces': sorted(q.name for q in (p / 'net').iterdir()) if (p / 'net').exists() else []})
artifact_names = ['board-usb-preflight-admin.py', 'admin-result.json', 'board_jtag_identify.tcl', 'jtag.stdout.txt', 'jtag.stderr.txt', 'device_properties.txt', 'hw_server_process.json']
artifacts = [{'path': str(base / f), 'sha256': hashlib.sha256((base / f).read_bytes()).hexdigest()} for f in artifact_names]
part = re.search(r'^PART\s+string\s+true\s+(\S+)', properties, re.M)
done = re.search(r'^REGISTER.CONFIG_STATUS.BIT\[13\]_DONE_INTERNAL_SIGNAL_STATUS\s+string\s+true\s+(\S+)', properties, re.M)
idcode = re.search(r'^IDCODE_HEX\s+string\s+true\s+(\S+)', properties, re.M)
data = {'schema': 1, 'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'host': 'dingjl@10.204.14.125',
        'scope': 'USB_ACL_PCI_INVENTORY_JTAG_IDENTIFICATION_ONLY',
        'usb': {'vendor_product': '0403:6010', 'acl_user': 'dingjl', 'persistent': False},
        'jtag': {'completed': 'AF_JTAG_IDENTIFY_COMPLETE' in log, 'targets': 1 if 'AF_JTAG_TARGET_COUNT 1' in log else None,
                 'devices': 1 if 'AF_JTAG_DEVICE_COUNT 1' in log else None, 'part': part.group(1) if part else None,
                 'idcode_hex': idcode.group(1) if idcode else None,
                 'existing_done': done.group(1) if done else None, 'clock_hz': 1000000, 'bitstream_downloaded': False, 'flash_written': False},
        'network_devices': devices, 'dmi_slot_map': {'9': 'CPU1 SLOT9 PCI-E 4.0 X16', '10': 'CPU2 SLOT10 PCI-E 4.0 X16'},
        'physical_left_right_mapping': 'NOT_VERIFIED', 'ku5p_pci_enumerated': False,
        'artifacts': artifacts,
        'limits': ['JTAG does not identify package or speed grade', 'Existing DONE=1 means an unidentified configuration is already active',
                   'No NIC driver load, link-mode changes, IP changes, PCIe rescan, reset, firmware download or flash operations',
                   'First board clock candidate is built separately and must be approved before SRAM download']}
(repo / 'reports/board-preflight-20261209.json').write_text(json.dumps(data, indent=2) + '\n')
print(json.dumps({'jtag': data['jtag'], 'network_devices': devices}))
