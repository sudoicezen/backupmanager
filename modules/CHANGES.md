# Add-on changes

Each add-on's own history, newest first (since 2026.12.10.254, add-ons have their own versions — see
[docs/ADDONS.md](../docs/ADDONS.md)). Changes made before that are in [CHANGELOG.md](../CHANGELOG.md).

## Docker / Podman (`container_common`)

- **15** (2026-12-23) — 📂 Other Files… in a stack's editor lists the settings files its containers have mounted from its folder (for Pangolin: config/config.yml and Traefik's traefik_config.yml and dynamic_config.yml), leaving out databases, logs and big or binary files. Keys and certificates (acme.json, *.key, *.pem) are listed but never opened. Each file is checked before saving (YAML, JSON, TOML), its version before is kept (🕘 Earlier Versions, per file), and 💾 Save & 🔄 Restart restarts only the containers that use it.
- **14** (2026-12-20) — a compose file that includes others is no longer called broken; deleting a stack whose compose file is gone doesn't say "nothing was done" while it goes on.
- **13** (2026-12-20) — 🕘 Earlier Versions lists only the versions of the files open in the editor (an override file's
  version was loaded over compose.yaml); ♻ Restore of a stack that's down asks about an override file next to it first, as ▶ Up does.
- **12** (2026-12-20) — Docker or Podman not answering is said and never taken for nothing there; networks in use are told from unused ones.
- **11** (2026-12-20) — a new stack never replaces an existing .env; a compose override file and the project name in .env count; Up asks about an override it did not know.
- **10** (2026-12-20) — all of a stack's compose files are used, also ones outside its folder; stacks sharing a folder
  are safe from each other's delete and move; unnamed volumes are data; a volume is restored only from its own data, and
  what was in it is kept; deleting stops when the copy or taking it down failed.
- **9** (2026-12-20) — deleting a stack's folder never goes into a disk or share mounted inside it.
- **8** (2026-12-15) — the Podman page works with podman-compose (it has no --project-directory:
  run from the stack's folder; its relative compose file names are read as full paths); a move whose steps failed is
  put back at once.
- **7** (2026-12-15) — a stack that isn't running isn't moved to Podman ("start it under Docker
  first": after the move there'd be nothing to check it against); the Podman page uses podman-compose when it's there
  (`podman compose` can hand the work to Docker's tool); a volume restore reads the whole tarball before emptying
  anything; a quote in a folder name is safe in "Save images".
- **6** (2026-12-15) — the undo puts the stack folder's own owner back too.
- **5** (2026-12-15) — a stack's folder and files from container labels count only inside that
  folder, and Delete lists the files; `$` kept in a converted container's command; a move of a stack with nothing
  running says it wasn't checked; the undo skips a file whose folder now leads elsewhere; folder names quoted.
- **4** (2026-12-15) — review fixes: a move to Podman that worked is no longer rolled back
  (podman-compose names containers `proj_svc_1`, Docker `proj-svc-1`: now matched by compose service); the undo
  script goes on past files that are gone and says which; nothing changes when the owners couldn't be recorded; a
  rollback puts the old owners back before Docker starts the stack, then checks it runs; a stack name from a hand-set
  label (an image's own) is ignored and every name is quoted in shell commands.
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

## Firewall (`firewall`)

- **5** (2026-12-20) — the automatic undo's files are whole and on the disk before they count.
- **4** (2026-12-20) — ufw rules are placed by what is in front of them, counted again right before the change; a rule that can't be placed is named.
- **3** (2026-12-20) — ufw: changing an open port to deny, reject or limit really changes it.
- **2** (2026-12-20) — the automatic undo of a change made over SSH puts the old rules back for real (ufw that was on,
  iptables that had none), also after a restart, and says "back" only when that worked.

## Other add-ons

- **Partitioning & Secure Wipe 5** (2026-12-20) — A USB drive over 2 TiB gets a partition table that can hold it.
- **Sharing 4** (2026-12-20) — Folders with your keys in them (~/.ssh, ~/.config, your home folder) can't be shared anonymously, over NFS either.
- **Recovery rehearsal 4** (2026-12-20) — Each app gets only its own database dump, and "Everything came back" is said only when every restore and check worked.
- **Backrest importer 8** (2026-12-20) — Freshly imported plans can be converted to a normal job; "every 22 days" schedules keep running.
docker, podman, vmlab, wireguard, firewall, sharing, backrestimport, disktools, remotehealth, uptime: **1** — the
versions in backupmanager 2026.12.10.254.

## Sharing (`sharing`)

- **8** (2026-12-20) — a folder or description with the word "error" in it can be shared; what the firewall box does when no network is given is said as it is.
- **7** (2026-12-20) — Samba's settings are copied for root to install in a file only you can read (it was readable by everyone); smb.conf keeps its own permissions (it was put back readable by everyone); a cancelled "Stop sharing?" leaves no copy behind (Samba and NFS).
- **6** (2026-12-20) — a new shared folder belongs to the person who writes in it; a folder closed to you is never given another owner.
- **5** (2026-12-20) — share and export files that are not plain text are read and kept as they are.
- **3** (2026-12-15) — anonymous access never acts as root: a root-owned folder's guests (Samba)
  and clients (NFS) act as nobody (before, every client was root there).
- **2** (2026-12-15) — shares made here were listed twice (the second as "other (smb.conf)").

## Backrest importer (`backrestimport`)

- **15** (next) — after moving a plan here again, the Setup Doctor asks again whether Backrest still runs it.
- **14** (2026-12-20) — after an import where a plan failed, only the plans that moved are named to turn off in Backrest, and the failed ones are said to stay on; "every 18 hours" (or any step that doesn't fit a day) runs every 12 hours (the nearest even step, more often) and says so — it ran at 00:00 and 18:00.
- **13** (2026-12-20) — a plan with a folder that's away, or not compared yet, is run before it's converted; backups it keeps on purpose are still let go when their days are over.
- **12** (2026-12-20) — a converted job's password is on the disk before the plan is switched off.
- **11** (2026-12-20) — a plan whose old password couldn't be read is not called put back; a Docker that doesn't answer is said.
- **10** (2026-12-20) — Convert to a Normal Job carries over the steps and limits and can be repeated after a cut-off.
- **9** (2026-12-20) — a folder mounted inside another is backed up too; importing again keeps the folders you added; logins stay out of its windows.
- **7** (2026-12-20) — a conversion to a normal job that's cut off half-way is said by the Setup Doctor (the plan's
  timer was already off, so nothing backed its folders up).
- **6** (2026-12-15) — uses the app's own number reader instead of a copy with the same name
  (while the add-on was on, the copy replaced the app's everywhere; they read numbers the same way).
- **5** (2026-12-15) — picks the right Backrest container (a running one, the mount closest to
  config.json); a repository with no env, or a plan with one path written as text, no longer crashes.
- **4** (2026-12-15) — a plan's rclone config that root keeps (/root/…) is read through sudo for the
  check — never taken as empty.
- **3** (2026-12-15) — a plan inside nested mounts (`/userdata` and `/userdata/photos`) maps
  through the innermost one (it mapped to the outer mount's empty mountpoint folder: an empty backup); a plan path of
  `/` works.
- **2** (2026-12-15) — a plan's relative paths and excludes that start with a dot (`.cache`) keep it
  (they were mapped to `/cache` — the wrong folder). Needs the next backupmanager (`br_rel_abs`).

## Rehearsal (`vmlab`)

- **9** (2026-12-20) — a database's emptied folder keeps its owner; works on computers whose language isn't English.
- **8** (2026-12-20) — the restore command in the rehearsal's guide names the repository itself: `sudo -E` isn't known to newer Ubuntu's sudo.
- **7** (2026-12-20) — the monthly rehearsal's timer survives a power cut right after it was made.
- **6** (2026-12-20) — one rehearsal at a time; a container engine that doesn't answer is said; a list of stacks is never empty by mistake.
- **5** (2026-12-20) — the rehearsal: fixes from the review of 2026-12-16.
- **3** (2026-12-15) — ending or removing a rehearsal names what couldn't be removed (restored
  files, a disk) and keeps it listed; the monthly run's report says so.
- **2** (2026-12-15) — two rehearsals whose names come out the same (`bmdr-<name>`, cut to 24
  characters) are refused (one would take the other's VM down and delete its restored files); re-planning into another
  rehearsal's folder is refused; a sync's view that couldn't be made read-only is unmounted at once, and ending a
  rehearsal deletes nothing while something is still mounted inside it.

## Disk tools (`disktools`)

- **7** (2026-12-20) — an extended partition shows what is inside it, and is protected like it.
- **6** (2026-12-20) — drives and their fstab lines are matched more strictly; a changed or busy drive is asked about again.
- **4** (2026-12-20) — Delete Partition takes the partition's number from the kernel, not from its name.
- **3** (2026-12-15) — the same-drive check is part of every drive-writing step (no tool can miss
  it); Add a Partition formats only the single partition it made.
- **2** (2026-12-15) — New Partition Table, Guided Partitioning and Delete Partition check right
  before writing that the drive's own name still leads to the same /dev/sdX (Wipe and NUKE already did).

## WireGuard (`wireguard`)

- **16** (2026-12-28) — ⚙ Settings shows the same ⚠️ as a new server when NAT is turned on there: this computer becomes a router for the tunnel, and IP forwarding stays on until a restart after the tunnel stops.
- **15** (2026-12-23) — 🔒 a device's config can be saved as a copy locked with a password (gpg, AES-256), to send by email: the app makes a password of 7 everyday words and shows it once, to be told by phone or text, never in the same email. 📥 Import Config… opens such a .gpg file with its password; without the app, `gpg -d` does.
- **14** (2026-12-21) — NAT's network interface is picked from a list of this computer's own (each with its address; the one to the internet first), and can be changed later in ⚙ Settings. A typed name that isn't there is refused: NAT did nothing with one, without a word. A tunnel saved with such a name says so on the page.
- **13** (2026-12-20) — a found tunnel that was started or stopped shows it after a refresh.
- **12** (2026-12-20) — re-issuing a device keeps its own config file: two devices named the same way never overwrite each other's private key.
- **11** (2026-12-20) — a config is on the disk before it takes the old one's place, here and on the other computer.
- **10** (2026-12-20) — import knows several servers and keeps each one's address out of the tunnel; files are only ever touched inside WireGuard's own folder.
- **9** (2026-12-20) — a tunnel of any name is told from your local network.
- **8** (2026-12-20) — importing a tunnel asks before it routes; a deploy says when the running tunnel keeps the old key.
- **7** (2026-12-20) — 📥 Import works (it showed the private key on the screen as the error); "only these users" routing
  comes up; a deploy never replaces the host's own config, nor sends a network it is on itself into the tunnel; a new tunnel
  never overwrites a config that's there.
- **6** (2026-12-15) — setting a host up again through its own tunnel no longer cuts it off: what was installed is
  still there to be asked for after the connection is lost.
- **5** (2026-12-15) — when a deploy's connection is lost, the host is asked which key it installed;
  without an answer its address stays with the key that worked.
- **4** (2026-12-15) — a re-deploy keeps the host's tunnel address (its old key keeps it until the new
  one is confirmed); every older key of that host goes once the new one works.
- **3** (2026-12-15) — every device gets its own config file (deploy to hosts too: `alice@nas` and
  `root@nas` shared one, with its private key); a re-deploy keeps the host's working tunnel until the new one is in
  place; the key copied to a host is removed even when installing fails.
- **2** (2026-12-15) — two device names that make the same file name are refused (the second
  overwrote the first one's config and key).

## Remote health (`remotehealth`)

- **3** (2026-12-20) — a mounted ISO image or DVD isn't a full disk.
- **2** (2026-12-20) — a changed host key is said, not "needs a key login".

## Uptime monitor (`uptime`)

- **6** (2026-12-20) — the status page's address is right on a computer without the hostname program.
- **5** (2026-12-20) — time asleep or switched off doesn't count as down; paused monitors aren't counted as down.
- **4** (2026-12-20) — the status page's timer survives a power cut right after it was made.
- **3** (2026-12-20) — checks and the status page: fixes from the review of 2026-12-16.
