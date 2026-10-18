"""Read the image's standard cloud-init plan without running any boot module."""
from pathlib import Path
import sys

from cloudinit.util import mergemanydict, read_conf, read_conf_with_confd

root = Path(sys.argv[1])
seeds = [root / name for name in ("boot/user-data", "boot/firmware/user-data")
         if (root / name).is_file()]
valid = False
if len(seeds) == 1 and not (root / "etc/cloud/cloud-init.disabled").exists():
    config = mergemanydict([read_conf(str(seeds[0])),
                           read_conf_with_confd(str(root / "etc/cloud/cloud.cfg"))])
    valid = (config.get("users") == ["default"]
             and config.get("system_info", {}).get("default_user", {}).get("name") == "kali"
             and "users_groups" in config.get("cloud_init_modules", [])
             and "set_passwords" in config.get("cloud_config_modules", []))
print("ready" if valid else "unavailable")
