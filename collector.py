import logging
from typing import Dict, List, Optional, Any
from pydbus import SystemBus

logger = logging.getLogger(__name__)

class SSDCollector:
    """Collects SSD health, wear, endurance, and SMART metrics via UDisks2 over D-Bus."""

    def __init__(self):
        self.bus = SystemBus()
        self.obj_manager = self.bus.get("org.freedesktop.UDisks2", "/org/freedesktop/UDisks2")["org.freedesktop.DBus.ObjectManager"]

    def discover_and_collect(self) -> List[Dict[str, Any]]:
        """Scans the system for all solid-state drives and collects wear metrics."""
        managed_objects = self.obj_manager.GetManagedObjects()
        block_devices = self._get_root_block_devices(managed_objects)
        ssd_list = []

        for drive_path, ifaces in managed_objects.items():
            if "org.freedesktop.UDisks2.Drive" not in ifaces:
                continue

            drive_iface = ifaces["org.freedesktop.UDisks2.Drive"]
            rot_rate = drive_iface.get("RotationRate", -1)
            # Filter out spinning hard drives (rot_rate > 0)
            if rot_rate > 0:
                continue

            is_nvme = "org.freedesktop.UDisks2.NVMe.Controller" in ifaces
            is_ata = "org.freedesktop.UDisks2.Drive.Ata" in ifaces

            if not (is_nvme or is_ata):
                continue

            model = drive_iface.get("Model", "Unknown")
            serial = drive_iface.get("Serial", "").strip()
            revision = drive_iface.get("Revision", "").strip()
            vendor = drive_iface.get("Vendor", "").strip()

            block_info = block_devices.get(drive_path, {})
            device_node = block_info.get("device", "N/A")
            size_bytes = block_info.get("size", drive_iface.get("Size", 0))

            try:
                if is_nvme:
                    metrics = self._collect_nvme_metrics(drive_path, ifaces)
                else:
                    metrics = self._collect_ata_metrics(drive_path, ifaces)

                metrics.update({
                    "drive_path": drive_path,
                    "device_node": device_node,
                    "model": model,
                    "serial": serial,
                    "revision": revision,
                    "vendor": vendor,
                    "size_bytes": size_bytes,
                    "interface": "NVMe" if is_nvme else "SATA",
                    "is_ssd": True,
                })
                ssd_list.append(metrics)
            except Exception as e:
                logger.warning(f"Failed to collect metrics for {model} ({drive_path}): {e}")

        return ssd_list

    def _get_root_block_devices(self, managed_objects: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """Maps drive D-Bus paths to their primary root block device nodes and sizes."""
        mapping = {}
        for path, ifaces in managed_objects.items():
            if "org.freedesktop.UDisks2.Block" in ifaces:
                block = ifaces["org.freedesktop.UDisks2.Block"]
                drive_path = block.get("Drive", "")
                if not drive_path:
                    continue

                raw_dev = block.get("Device", [])
                dev_str = bytes(raw_dev).decode("utf-8", errors="ignore").rstrip("\x00")
                size = block.get("Size", 0)

                # Identify primary drives: has PartitionTable or matches base naming
                has_ptable = "org.freedesktop.UDisks2.PartitionTable" in ifaces
                if has_ptable:
                    mapping[drive_path] = {"device": dev_str, "size": size}
                elif drive_path not in mapping and not any(dev_str.endswith(f"p{i}") for i in range(1, 10)):
                    mapping[drive_path] = {"device": dev_str, "size": size}

        return mapping

    def _collect_nvme_metrics(self, drive_path: str, ifaces: Dict[str, Any]) -> Dict[str, Any]:
        """Extracts SMART and wear telemetry from NVMe controllers."""
        drive_proxy = self.bus.get("org.freedesktop.UDisks2", drive_path)
        nvme_ctrl = drive_proxy["org.freedesktop.UDisks2.NVMe.Controller"]

        # Call SmartGetAttributes
        try:
            attrs = nvme_ctrl.SmartGetAttributes({})
        except Exception:
            attrs = {}

        percent_used = int(attrs.get("percent_used", 0))
        # Remaining endurance: 0 to 100% (can drop below 0 if percent_used > 100)
        endurance_remaining_pct = max(0.0, 100.0 - float(percent_used))

        avail_spare = float(attrs.get("avail_spare", 100))
        spare_thresh = float(attrs.get("spare_thresh", 0))

        written_bytes = int(attrs.get("total_data_written", 0))
        read_bytes = int(attrs.get("total_data_read", 0))

        # Temperature handling (stored in Kelvin)
        kelvin_temp = float(nvme_ctrl.SmartTemperature) if hasattr(nvme_ctrl, "SmartTemperature") else 0.0
        temp_c = round(kelvin_temp - 273.15, 1) if kelvin_temp > 0 else 0.0

        poh = int(nvme_ctrl.SmartPowerOnHours) if hasattr(nvme_ctrl, "SmartPowerOnHours") else 0
        power_cycles = int(attrs.get("power_cycles", 0))
        unsafe_shutdowns = int(attrs.get("unsafe_shutdowns", 0))
        media_errors = int(attrs.get("media_errors", 0))
        num_err_logs = int(attrs.get("num_err_log_entries", 0))

        return {
            "percent_used": percent_used,
            "endurance_remaining_pct": endurance_remaining_pct,
            "avail_spare_pct": avail_spare,
            "spare_thresh_pct": spare_thresh,
            "total_bytes_written": written_bytes,
            "total_tbw": round(written_bytes / (1024 ** 4), 3),
            "total_bytes_read": read_bytes,
            "total_tbr": round(read_bytes / (1024 ** 4), 3),
            "temperature_c": temp_c,
            "power_on_hours": poh,
            "power_cycles": power_cycles,
            "unsafe_shutdowns": unsafe_shutdowns,
            "media_errors": media_errors,
            "error_log_count": num_err_logs,
            "reallocated_sectors": 0,
            "used_reserved_blocks": 0,
            "erase_fail_count": 0,
            "program_fail_count": 0,
            "smart_status": "Healthy" if percent_used < 95 and avail_spare > spare_thresh else "Warning",
        }

    def _collect_ata_metrics(self, drive_path: str, ifaces: Dict[str, Any]) -> Dict[str, Any]:
        """Extracts SMART and wear telemetry from SATA SSDs."""
        drive_proxy = self.bus.get("org.freedesktop.UDisks2", drive_path)
        ata_iface = drive_proxy["org.freedesktop.UDisks2.Drive.Ata"]

        try:
            attrs_list = ata_iface.SmartGetAttributes({})
        except Exception:
            attrs_list = []

        attrs_dict = {}
        for item in attrs_list:
            # Tuple structure: (id, name, flags, value, worst, threshold, raw, pretty, extra)
            attr_id = int(item[0])
            name = str(item[1])
            val = int(item[3])
            worst = int(item[4])
            raw = int(item[6])
            attrs_dict[attr_id] = {
                "name": name,
                "value": val,
                "worst": worst,
                "raw": raw,
            }

        # Attribute 177: wear-leveling-count (normalized 100 -> 0)
        # Attribute 231: ssd-life-left / endurance remaining
        endurance_remaining = 100.0
        percent_used = 0.0

        if 177 in attrs_dict:
            # Wear leveling count normalized value indicates remaining life percentage
            endurance_remaining = float(attrs_dict[177]["value"])
            percent_used = max(0.0, 100.0 - endurance_remaining)
        elif 231 in attrs_dict:
            endurance_remaining = float(attrs_dict[231]["value"])
            percent_used = max(0.0, 100.0 - endurance_remaining)
        elif 233 in attrs_dict:
            # Media wear out indicator
            endurance_remaining = float(attrs_dict[233]["value"])
            percent_used = max(0.0, 100.0 - endurance_remaining)

        # Attribute 241: Total LBAs written (512 bytes per sector for standard drives)
        lbas_written = attrs_dict.get(241, {}).get("raw", 0)
        written_bytes = lbas_written * 512

        # Attribute 242: Total LBAs read
        lbas_read = attrs_dict.get(242, {}).get("raw", 0)
        read_bytes = lbas_read * 512

        # Temperature (Kelvin)
        kelvin_temp = float(ata_iface.SmartTemperature) if hasattr(ata_iface, "SmartTemperature") else 0.0
        temp_c = round(kelvin_temp - 273.15, 1) if kelvin_temp > 0 else 0.0

        # Power on hours
        poh_sec = int(ata_iface.SmartPowerOnSeconds) if hasattr(ata_iface, "SmartPowerOnSeconds") else 0
        if poh_sec > 0:
            poh = poh_sec // 3600
        else:
            poh_raw = int(attrs_dict.get(9, {}).get("raw", 0))
            # Some drives report milliseconds, some seconds, some hours
            if poh_raw > 10_000_000_000:
                poh = poh_raw // (1000 * 3600)
            elif poh_raw > 10_000_000:
                poh = poh_raw // 3600
            else:
                poh = poh_raw

        power_cycles = attrs_dict.get(12, {}).get("raw", 0)
        reallocated_sectors = attrs_dict.get(5, {}).get("raw", 0)
        used_reserved = attrs_dict.get(179, {}).get("raw", 0)
        prog_fail = attrs_dict.get(181, {}).get("raw", 0)
        erase_fail = attrs_dict.get(182, {}).get("raw", 0)
        uncorrectable = attrs_dict.get(187, {}).get("raw", 0)

        failing = getattr(ata_iface, "SmartFailing", False)

        return {
            "percent_used": round(percent_used, 1),
            "endurance_remaining_pct": round(endurance_remaining, 1),
            "avail_spare_pct": 100.0 - min(100.0, float(used_reserved)),
            "spare_thresh_pct": 10.0,
            "total_bytes_written": written_bytes,
            "total_tbw": round(written_bytes / (1024 ** 4), 3),
            "total_bytes_read": read_bytes,
            "total_tbr": round(read_bytes / (1024 ** 4), 3),
            "temperature_c": temp_c,
            "power_on_hours": poh,
            "power_cycles": power_cycles,
            "unsafe_shutdowns": 0,
            "media_errors": uncorrectable,
            "error_log_count": 0,
            "reallocated_sectors": reallocated_sectors,
            "used_reserved_blocks": used_reserved,
            "erase_fail_count": erase_fail,
            "program_fail_count": prog_fail,
            "smart_status": "Warning" if failing or reallocated_sectors > 0 or percent_used >= 95 else "Healthy",
        }

    def trigger_smart_update(self, drive_path: str) -> bool:
        """Requests UDisks2 to perform an active SMART telemetry poll from the drive firmware."""
        try:
            drive_proxy = self.bus.get("org.freedesktop.UDisks2", drive_path)
            if "org.freedesktop.UDisks2.NVMe.Controller" in drive_proxy:
                drive_proxy["org.freedesktop.UDisks2.NVMe.Controller"].SmartUpdate({})
            elif "org.freedesktop.UDisks2.Drive.Ata" in drive_proxy:
                drive_proxy["org.freedesktop.UDisks2.Drive.Ata"].SmartUpdate({})
            return True
        except Exception as e:
            logger.warning(f"SmartUpdate failed for {drive_path}: {e}")
            return False
