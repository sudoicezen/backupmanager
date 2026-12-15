# Add-on changes

Each add-on's own history, newest first (since 2026.12.10.254, add-ons have their own versions — see
[docs/ADDONS.md](../docs/ADDONS.md)). Changes made before that are in [CHANGELOG.md](../CHANGELOG.md).

## Docker / Podman (`container_common`)

- **3** (2026-12-14) — 🔄 **Move a compose stack from Docker to rootless Podman** (a stack's menu): checks first and
  refuses with the reason (it manages Docker through its socket, data in a named volume, a host port below 1024, a
  folder that isn't yours alone, no podman-compose); the plan is shown and agreed to; an undo script of who owned
  every file is written before anything changes; the Docker copy is stopped with its restart set to 'no' (a reboot
  never starts it next to the Podman one) and kept until you remove it; its folders are given to you; Podman starts
  it from its folder and every container is checked — if one didn't start, Podman's copy is taken down and Docker's
  started again with its restart settings as they were. Real runs on Docker 28 / Podman 4.9 found and fixed: no
  `--project-directory` in podman-compose, `podman compose` handing the work to Docker's own compose (Docker's
  daemon!), a rollback that stopped at its first error, and compose not noticing a `docker update`.
- **2** — the version in backupmanager 2026.12.10.254.

## Other add-ons

docker, podman, vmlab, wireguard, firewall, sharing, backrestimport, disktools, remotehealth, uptime: **1** — the
versions in backupmanager 2026.12.10.254.
