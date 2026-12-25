# Ethical use

[Türkçe](tr/etik-kullanim.md)

Run Kapici only on networks you own or where the administrator has given you written permission.

- Tell the other people on your home network (family, flatmates) that devices are being listed.
- The MAC addresses and device names it collects can count as personal data (for example under the GDPR or Turkey's KVKK). Do not share them, and hide them in screenshots.
- A name such as "Ayşe's phone" (`kapici name set`) links a device, and when it was home, to a person. Tell that person, or use a neutral name, and hide names in screenshots.
- Kapici locks itself to your home network: the first saved scan records the network and your router, and Kapici refuses to scan anywhere else. If you take a laptop with Kapici to a café or an office, scheduled scans stop there instead of sweeping someone else's network. See `kapici home` and `kapici home forget`.
- Scheduled scans keep collecting this data without you watching. Set them up only where the people on the network know about it, and stop them with `kapici schedule remove`.
- Backups and exports hold the same personal data and are not encrypted. Keep them off shared or synchronised folders, and delete the ones you no longer need.
- When reporting bugs, replace your real MAC/IP addresses before sending.
