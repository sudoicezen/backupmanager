# --- 🧪 PRACTICE LAB EXERCISES: the steps, their checks, the guide window, the faults ---
LAB_EXERCISES: list[dict] = [
    {"id": "start", "title": "Find your way around", "where": "lab-main", "intro": 'This lab is a small pretend network of throw-away virtual machines: lab-main (where you are now), lab-nas (a file server), lab-cloud (a pretend cloud) and maybe lab-desktop. Nothing here can hurt your real computer, so try things — break them, even. Every exercise is a few steps; finished steps tick themselves.',
     "tasks": [
        ("You're running backupmanager-lab on lab-main. This panel follows you: it shows what to do next, "
         "▶ Take me there opens the right page, and finished steps tick themselves.", "view-home", "started"),
        ("Open the ≡ menu (top left) and look through the categories; Ctrl+P finds any page or button by name. "
         "Then tick this step (✔).", "view-home", "")]},
    {"id": "ssh", "title": "SSH: log in to the other machines with a key", "where": "lab-main → lab-nas, lab-cloud",
     "intro": 'SSH is how one Linux computer logs in to another. A KEY is a pair of files: a private one that stays on lab-main and a public one you put on the other machine once. After that, lab-main logs in without a password — which is what backups, copies and remote checks need, because nobody is there to type it. There are two ways to tell backupmanager about a machine — type its name in, or let it search the network — and you\'ll use both.',
     "tasks": [
        ("Way 1 — type the host in yourself (lab-nas).\n"
         "  1. @@MENU:view-ssh@@. No key under 'Local SSH Keys' yet? + Generate New Key: type ed25519, keep the "
         "name id_ed25519, and just press Enter at the passphrase questions.\n"
         "  2. ≡ Actions › ➕ Add Host… › ✏️ Type the address:  Address  lab-nas   Log in as  lab   Key login  'Set it up now' "
         "› Add Host.\n"
         "  3. It asks for the password ONCE:  @@LABPW@@  (the same on every lab VM).\n"
         "  4. Then it asks '☁️ Configure an rclone remote for this host?' — press Cancel this time. You'll make "
         "lab-nas's remote by hand in the next exercise (⚙️ Remote Setup), so you see both ways.",
         "view-ssh", "ssh:lab-nas"),
        ("Way 2 — let backupmanager search for the host (lab-cloud).\n"
         "  1. ≡ Actions › ➕ Add Host… › 🔍 Scan my network.  Range: 192.168.123.0/24 (the lab network — if another network is "
         "shown, pick this one under Network) › 🔍 Scan.\n"
         "  2. It lists every machine that runs an SSH server. Tick only the row for lab-cloud (192.168.123.12) — "
         "Enter or a click ticks it.\n"
         "  3. Log in as:  lab   › Continue to Key Setup →  and the password  @@LABPW@@  once more.\n"
         "  4. This time say yes when it asks '☁️ Configure an rclone remote for this host?': 'Create the SFTP "
         "remote automatically', Remote name:  lab-cloud  › Continue.\n"
         "From now on no password is ever needed — that's what every remote feature relies on.",
         "view-ssh", "ssh:lab-cloud"),
        ("Check: the rclone remote lab-cloud now exists — it's in the SSH page's hosts list and on "
         "@@MENU:view-remotes@@. That was the quick way to make a remote. (Pressed Cancel by mistake? Select "
         "lab-cloud in the hosts list › ☁️ Create rclone Remote for Host….)", "view-ssh", "sftp:lab-cloud")]},
    {"id": "rclone", "title": "rclone: connect three kinds of 'cloud'", "where": "lab-main",
     "intro": "rclone is the program that talks to storage somewhere else: a cloud service (Google Drive, Backblaze, "
              "Amazon S3…), another computer, or just a folder. Each place you set up is called a REMOTE — a short "
              "name, like lab-s3, that stands for 'this storage, with these login details'. Once a remote exists, "
              "every backup, sync and mount can use it by name, e.g. lab-s3:backups. The lab has pretend clouds, so "
              "you can try the three most common kinds without an account anywhere. You already made one remote "
              "the quick way (lab-cloud, in exercise 2); here you make them by hand, which works for every kind: "
              "⚙️ Remote Setup › ➕ Add a NEW remote, a name and a type, then the few details that type needs.",
     "tasks": [
        ("Remote 1 — another computer, over SSH (rclone calls this SFTP). It's how you'd back up to a NAS or a "
         "friend's server.\n"
         "  1. @@MENU:view-remotes@@ › ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-sftp    Storage type: sftp    › Next\n"
         "  3. At the top, 'Pick a host you've already set up' lists the hosts from exercise 2. Choose "
         "lab@lab-nas — it fills in these three for you (or type them; key_file has a 📂 Browse… button that opens "
         "your ~/.ssh folder):\n"
         "       host: lab-nas\n"
         "       user: lab\n"
         "       key_file: ~/.ssh/id_ed25519   (the key from exercise 2 — so no password is stored)\n"
         "     Leave everything else empty.\n"
         "  4. Create. A terminal shows rclone's answer — press Enter to come back.\n"
         "  5. Two questions follow, one after the other:\n"
         "       '🔐 lab-sftp: is ready. Add an encrypted folder on it too?' — choose  ✖ No — keep lab-sftp: plain\n"
         "       '🔎 Look for existing backups?' — Cancel (a new remote has nothing to find yet).\n"
         "Test it: Enter on lab-sftp in the list › 🧪 Test it. You should see '✅ It works' and what's in lab's home "
         "folder on lab-nas: hidden files such as .bashrc and .profile, and the .ssh/ folder (where exercise 2 put "
         "your key). That's lab-nas, seen through rclone. An ❌ with 'permission denied' means the key isn't set up "
         "on lab-nas — go back to exercise 2. 📂 Browse Selected Remote… lets you look around inside.", "view-remotes",
         "remote:lab-sftp"),
        ("Remote 2 — S3 object storage, the kind Amazon S3, Backblaze B2 and Wasabi sell. The lab-cloud machine "
         "runs MinIO, a small S3 server, so this one is a real S3 remote.\n"
         "  1. ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-s3    Storage type: s3    › Next\n"
         "  3. Provider: Minio    › Next\n"
         "  4. Fill in only these, leave everything else empty:\n"
         "       access_key_id: labadmin\n"
         "       secret_access_key: @@LABPW@@\n"
         "       endpoint: http://lab-cloud:9000\n"
         "  5. Create, then Enter to come back. It asks 'Add an encrypted folder on it too?' — that's the next "
         "step, so read it before you answer.\n"
         "MinIO already has two buckets (an S3 word for top-level folders): backups and locked — 🧪 Test it on "
         "lab-s3 shows them.",
         "view-remotes", "remote:lab-s3"),
        ("Encrypt it. Right after lab-s3 was made, the app asks 'Add an encrypted folder on it too?' — choose "
         "🔐 Yes — make 'lab-s3-crypt:'. (Missed it? Select lab-s3 in the list › 🔐 Add Encryption to Selected "
         "Remote…)\n"
         "       Name of the encrypted remote: lab-s3-crypt\n"
         "       Store the encrypted files in: a folder of its own\n"
         "       Folder name: backups/crypt\n"
         "       Passwords: Make strong ones for me   (in the lab they're simply @@LABPW@@)\n"
         "After the passwords window it asks '🔎 Look for existing backups?' — Cancel.\n"
         "What you get: a SECOND remote, lab-s3-crypt, that sits on top of lab-s3. Anything saved through it is "
         "scrambled — file contents and names — before it leaves this computer, so the cloud only ever sees "
         "gibberish. You'll see that with your own eyes in the next exercise.", "view-remotes", "crypt:lab-s3"),
        ("Remote 3 — a remote named lab-local that is really just a folder on this computer. It acts like a "
         "'cloud' without being one: handy for trying things out, and the same idea as pointing a backup at a USB "
         "drive. rclone calls this type 'alias' (another name for a folder).\n"
         "  1. ⚙️ Remote Setup › ➕ Add a NEW remote.\n"
         "  2. Name: lab-local   (that's the remote's name)    Storage type: alias    › Next\n"
         "  3. remote: /home/lab/cloud-sim   (the lab made this folder; on a lab built before Dec 2026: mkdir ~/cloud-sim in a lab-main shell first)\n"
         "  4. Create. A folder can't get an encrypted twin here, so the only question is '🔎 Look for existing "
         "backups?' — Cancel.\n"
         "Done: the Remotes page lists lab-cloud, lab-sftp, lab-s3, lab-s3-crypt and lab-local. Names you'll use "
         "from now on.", "view-remotes", "remote:lab-local")]},
    {"id": "mount", "title": "Mounts, and moving a mount point", "where": "lab-main", "intro": "Mounting makes storage look like a normal folder: open ~/cloud and you're really looking at lab-s3. Programs that only know folders can then use the cloud too.",
     "tasks": [
        ("@@MENU:view-mounts@@: mount lab-s3-crypt: at ~/cloud. Copy a file in, then look at the bucket in the MinIO console "
         "(http://192.168.123.12:9001 from your computer): only scrambled names.", "view-mounts", "mount:lab-s3"),
        ("Edit the mount and change its folder to ~/mnt/cloud. When asked, let it carry along anything that "
         "used the old folder.", "view-mounts", "mount:mnt/cloud")]},
    {"id": "zfs", "title": "ZFS: a mirrored pool from two blank disks", "where": "lab-main", "intro": 'ZFS is a way to store data that checks every block for damage and can keep two copies on two disks (a MIRROR) — if one disk dies, nothing is lost. A POOL is the set of disks; DATASETS are folders inside it with their own settings.',
     "tasks": [
        ("@@MENU:view-disks@@: find the three blank disks (serial lab-main-data1..3). Nothing to do yet — note "
         "their /dev/disk/by-id names. Tick this step.", "view-disks", ""),
        ("@@MENU:view-zfs@@: create a mirror pool 'tank' from data1 + data2 (by-id paths).", "view-zfs", "zpool:tank"),
        ("Add datasets tank/data and tank/photos (compression on), and put files in: "
         "sudo cp -r /usr/share/doc /tank/data/", "view-zfs", "zfs:tank/data")]},
    {"id": "snap", "title": "Snapshots: undo a deletion", "where": "lab-main", "intro": "A SNAPSHOT is a picture of a dataset at one moment. It takes no time and almost no space, and you can go back to it. It's not a backup (it's on the same disks), but it's the fastest undo there is.",
     "tasks": [
        ("@@MENU:view-zfs-snap@@: schedule snapshots of tank/data (hourly, keep 24) and take one now.", "view-zfs-snap",
         "snapsched"),
        ("Delete a folder in /tank/data, then get it back from the snapshot (browse it or roll back). Tick when "
         "it's back.", "view-zfs-snap", "")]},
    {"id": "usb", "title": "A pretend USB drive", "where": "lab-main", "intro": "A blank disk needs a FILESYSTEM (here ext4) before it can hold files, and a MOUNT POINT (a folder) where it appears. This is what you'd do with a real USB backup drive.",
     "tasks": [
        ("@@MENU:view-disks@@: format lab-main-data3 as ext4, label LABUSB, and mount it at /mnt/usb (by UUID, nofail — "
         "the app suggests both).", "view-disks", "ismount:/mnt/usb")]},
    {"id": "sync", "title": "Syncs: one-way and two-way", "where": "lab-main", "intro": "A SYNC makes one place look like another. One-way: changes go from A to B only. Two-way: changes on either side are copied to the other. Note that a sync copies deletions too — that's why it isn't a backup.",
     "tasks": [
        ("@@MENU:view-syncs@@: a one-way sync ~/Documents → lab-sftp:sync/docs (the lab made ~/Documents for you — put a file or two in it).", "view-syncs",
         "sync:lab-sftp"),
        ("A two-way sync (bisync) ~/shared ↔ lab-local:shared. Change a file on each side and run it.",
         "view-syncs", "bisync:lab-local")]},
    {"id": "syncthing", "title": "Syncthing: a folder that stays the same on two machines", "where": "lab-main ↔ lab-nas",
     "intro": "Syncthing keeps a folder the same on several devices, directly between them — no cloud in the middle. Each device has an ID; two devices trust each other once they know each other's ID.",
     "tasks": [
        ("@@MENU:view-syncthing@@ › ▶ Install & Start. It shows lab-main's device ID.", "view-syncthing",
         "stmain"),
        ("In the lab-nas terminal (it opened on your computer), install and start Syncthing there and let it trust "
         "lab-main:\n"
         "  sudo apt install -y syncthing\n"
         "  sudo loginctl enable-linger lab; systemctl --user enable --now syncthing; sleep 5\n"
         "  syncthing cli config devices add --device-id @@STID@@ --name lab-main\n"
         "  syncthing cli config devices @@STID@@ auto-accept-folders set true\n"
         "  syncthing cli show system | grep myID      ← lab-nas's ID, for the next step", "view-syncthing",
         "nas:syncthing cli show system >/dev/null"),
        ("➕ Share a Folder: ~/Sync with a new device — paste lab-nas's ID, name it lab-nas, keep versioning on.",
         "view-syncthing", "stshared"),
        ("Put a file in ~/Sync on lab-main — in a few seconds it's in ~/Sync on lab-nas (the terminal shows it).",
         "view-syncthing", "nas:test -n \"$(ls -A ~/Sync 2>/dev/null | grep -v '^\\.st')\""),
        ("Delete it on lab-nas (rm ~/Sync/…): it disappears on lab-main too — sync isn't backup. But versioning "
         "kept it: it's in ~/Sync/.stversions on lab-main. Tick when you've found it.", "view-syncthing", "")]},
    {"id": "desktop", "title": "A desktop computer joins (graphical)", "where": "lab-desktop — its screen opens by itself",
     "intro": 'Everything so far was done on a server. Here a normal desktop computer backs itself up to the NAS — what most people at home would do.',
     "tasks": [
        ("The lab-desktop window opened on your computer: an Xfce desktop, logged in as lab. Open the file manager, "
         "press Ctrl+L and type  sftp://lab@lab-nas/  — the NAS seen from a desktop (password  @@LABPW@@ ). "
         "Tick when you see its files.", "view-home", ""),
        ("On lab-desktop open a Terminal and run  ./backupmanager.py  (the normal version). @@MENU:view-remotes@@ › Remote Setup: "
         "an SFTP remote 'lab-sftp' to lab-nas. Then Home › 🚀 Set Up My First Backup: Documents → ☁️ A place I already set up → lab-sftp. "
         "Run it — the lab-nas terminal shows it arrive in ~/backups.", "view-home", ""),
        ("Delete a file in ~/Documents on lab-desktop and get it back with 🔎 Find a File in Any Backup. Tick when "
         "it's back.", "view-home", "")]},
    {"id": "backup", "title": "Backups: restic to two places, borg over SSH", "where": "lab-main", "intro": 'A BACKUP keeps old versions: you can go back to how things were last week. restic and borg are two backup programs; a REPOSITORY is where one keeps its backups. Good practice: more than one place.',
     "tasks": [
        ("@@MENU:view-restic@@: back up /tank/data to /mnt/usb/restic.", "view-restic", "restic:/mnt/usb"),
        ("Add a second destination to it: lab-s3:backups/restic (🗂️ Destinations).", "view-restic",
         "restic:lab-s3"),
        ("Backup Now, then browse a snapshot and restore one file into a new folder.", "view-restic",
         "restic-ran"),
        ("@@MENU:view-borg@@: back up /etc to ssh://lab@lab-nas/home/lab/borg. Borg must be on both ends: the page "
         "offers to install it here, and on lab-nas run  sudo apt install -y borgbackup  (./lab-ssh.sh nas).",
         "view-borg", "borg:lab-nas"),
        ("Oops, a duplicate: make a second restic job of /tank/data to lab-sftp:restic-dup. Then @@MENU:view-doctor@@ › "
         "🔀 Merge All Duplicate Jobs — one job with all three destinations.", "view-doctor", "merged")]},
    {"id": "db", "title": "A database container with dumps", "where": "lab-main", "intro": "A database that's running can't simply be copied — the copy may be broken. A DUMP asks the database to write out a clean copy first; the backup then saves that.",
     "tasks": [
        ("@@MENU:view-docker@@ — say yes when it offers to install Docker and the module. Then in a shell: "
         "docker run -d --name labdb "
         "-e POSTGRES_PASSWORD=lab postgres:16", "view-docker", "docker:labdb"),
        ("Give the restic job a pre-step that dumps labdb (Enter on the job › ✏️ Edit › 🗄️ Pre-backup steps). Back up.", "view-restic",
         "dbdump"),
        ("Drop something (docker exec labdb psql -U postgres -c 'create table t(x int)' … then drop it) and "
         "restore it: Enter on labdb › 🗄 Restore a database dump. Tick when it's back.", "view-docker", ""),
        ("Many programs keep a SQLite file instead (Home Assistant, Vaultwarden…). Make one: sqlite3 "
         "/tank/data/app.db \"create table notes(t); insert into notes values('hi')\" — then Pre-steps › ➕ Dump "
         "SQLite… on /tank/data/app.db: a consistent copy even while a program writes to it.", "view-restic",
         "prestep:sqlite")]},
    {"id": "deploy", "title": "Deploy to a remote system: Btrfs on lab-nas", "where": "lab-main → lab-nas",
     "intro": 'backupmanager is one file: you can copy it to another machine and run it there. A job can be copied too, so the other machine backs up to the same places.',
     "tasks": [
        ("@@MENU:view-ssh@@ › 📁 File Copy: upload ~/backupmanager.py to lab-nas.", "view-ssh", "nasfile"),
        ("Open an interactive session to lab-nas and run ./backupmanager.py there: Btrfs › make a RAID1 "
         "filesystem from lab-nas-data1 + data2, mounted at /srv/backup (read the fstab line it writes).",
         "view-ssh", "nasbtrfs"),
        ("Copy a job to another computer: Enter on the restic job › 📤 Copy this job… → send it to lab-nas.",
         "view-restic", "nas:ls ~/backupmanager-job-*.json >/dev/null 2>&1"),
        ("On lab-nas (its backupmanager): @@MENU:view-cfgbak@@ › 📥 Import a Job. It uses the same repositories — "
         "nothing new is created. Tick when it's there.", "view-cfgbak", "")]},
    {"id": "replicate", "title": "Replication: a ready-to-use ZFS copy on lab-nas", "where": "lab-main → lab-nas",
     "intro": 'REPLICATION sends a ZFS dataset to another machine and keeps it up to date, sending only what changed. The copy there is ready to use straight away.',
     "tasks": [
        ("In the lab-nas terminal: a pool from its third blank disk, and permission for user lab to receive "
         "into it (no sudo needed for replication then):\n"
         "  sudo zpool create backup /dev/disk/by-id/virtio-lab-nas-data3\n"
         "  sudo zfs allow lab create,mount,receive,destroy,snapshot,hold,release backup",
         "view-servers", "nas:zpool list -H backup >/dev/null"),
        ("@@MENU:view-servers@@ › 🔁 ZFS Replication › ➕ New: tank/data → lab-nas, dataset backup/data, every "
         "15 minutes. Then ▶ Run it now: the first run sends everything.", "view-servers",
         "nas:zfs list -H backup/data >/dev/null"),
        ("Change some files in /tank/data and ▶ Run it again — only the change travels (watch the snapshots appear "
         "in the lab-nas terminal). Unlike a backup, the copy is ready to use: on lab-nas, sudo zfs mount "
         "backup/data; ls /backup/data. Tick when you've looked.", "view-servers", "")]},
    {"id": "restserver", "title": "Your own append-only backup server", "where": "lab-main → lab-nas", "intro": "An APPEND-ONLY backup server accepts new backups but refuses to delete old ones — so ransomware on lab-main, which has the password, still can't destroy them.",
     "tasks": [
        ("@@MENU:view-servers@@ › 🏠 Set Up a restic Server: on lab@lab-nas, data /srv/restic, port 8000, "
         "append-only, and add it to your restic job.", "view-servers", "restsrv"),
        ("Backup Now — the lab-nas terminal shows the repository fill up.", "view-restic",
         "nas:sudo -n ls /srv/restic/lab-main/snapshots 2>/dev/null | grep -q ."),
        ("Now be the ransomware: in a shell on lab-main, try to delete there —\n"
         "  set -a; . ~/.config/backupmanager/secrets/rest-lab-nas-8000.env; set +a\n"
         "  restic --password-file <the job's password file> forget --keep-last 1 --prune\n"
         "The server refuses. (The password file is listed under Enter on the job › 📄 What this made.) Tick when "
         "you've seen it refuse.", "view-restic", "")]},
    {"id": "move", "title": "Things move: drives and folders", "where": "lab-main", "intro": 'Drives get new mount points and folders get renamed. Here you see how backupmanager notices and follows them instead of quietly backing up nothing.',
     "tasks": [
        ("Unmount /mnt/usb and mount it at /mnt/usb2 instead, then run the restic job: the breadcrumbs notice "
         "and offer to follow it. Tick when the job works again.", "view-restic", ""),
        ("sudo zfs rename tank/photos tank/pictures, then @@MENU:view-doctor@@: let it find where it went. Tick "
         "when done.", "view-doctor", "")]},
    {"id": "secure", "title": "Security check and an undeletable copy", "where": "lab-main", "intro": "A quick check of the usual weak spots (file permissions, passwords lying around), and a cloud copy that can't be deleted for a set time — not even by you.",
     "tasks": [
        ("@@MENU:view-seccheck@@: 🔧 Fix the Simple Ones.", "view-seccheck", "secsimple"),
        ("Try what's too strict for everyday use — safely, here: add lab-s3:locked/restic as a destination and "
         "mark it append-only (@@MENU:view-ransom@@ › Make a Cloud Copy Undeletable).", "view-ransom",
         "appendonly")]},
    {"id": "cfgbak", "title": "Back up backupmanager itself", "where": "lab-main", "intro": 'If lab-main dies, you need its settings back too — the jobs, the remotes, the passwords. Back them up somewhere else, and keep the passwords on paper.',
     "tasks": [
        ("@@MENU:view-cfgbak@@: schedule one to lab-sftp: — somewhere that isn't lab-main.", "view-cfgbak", "cfgbak"),
        ("@@MENU:view-recovery@@ › 🧾 make the disaster-recovery sheet. Copy the repository passwords to your own "
         "computer (they're under ~/.config/backupmanager).", "view-recovery", "drsheet"),
        ("🔑 @@MENU:view-recovery@@ › Printable Password Page — the other half of the sheet. Look at it, then let it "
         "delete the file.", "view-recovery", "pwpage")]},
    {"id": "faults", "title": "When things break: failures and the alerts they send", "where": "lab-main",
     "intro": 'Here you break things on purpose (💥 in the guide panel) and see what notices: the alerts, the health checks, ZFS repairing itself. Every 💥 has an Undo.',
     "tasks": [
        ("@@MENU:view-notify@@ › ⚙️ Configure: ntfy URL http://lab-cloud:8080/lab-alerts — the lab's alert inbox. "
         "Open http://192.168.123.12:8080/lab-alerts in a browser on your computer, then 🧪 Send Test.",
         "view-notify", "ntfy"),
        ("@@MENU:view-osalerts@@: turn them on (every 5 min), with the ZFS and disk-full checks.",
         "view-osalerts", "osalerts"),
        ("💥 (in this panel) › Pull out the USB drive. Run the restic job: it refuses to back up to a missing drive "
         "and the alert lands in the inbox. Then 💥 › Undo.", "view-restic", ""),
        ("💥 › A disk of the ZFS mirror dies. Within 5 minutes the inbox gets 'ZFS pool problem'; @@MENU:view-diskhealth@@ shows "
         "tank DEGRADED — and the data is all still there. Undo, and watch the pool resilver.", "view-diskhealth", ""),
        ("💥 › Silent corruption — nothing notices. @@MENU:view-diskhealth@@ › scrub tank: ZFS finds the damaged blocks and "
         "repairs them from the other half. (This is what a monthly scrub is for.)", "view-diskhealth", ""),
        ("💥 › The cloud goes offline, then Backup Now: the USB copy succeeds, lab-s3 fails, and the alert says "
         "which. Look at the Mounts page too. Undo.", "view-restic", ""),
        ("💥 › The USB drive fills up. Back up: 'no space left', and OS Error Alerts warn about the full disk. "
         "@@MENU:view-recovery@@ › 💾 When Do the Destinations Fill Up? shows it too. Undo.", "view-restic", ""),
        ("A NAS that sleeps: Pre-steps › ⏰ Wake a sleeping NAS first: lab-nas, MAC 52:54:00:b4:7a:0b. Then 💥 › "
         "lab-nas goes offline and Backup Now: it sends the wake-up, waits, and reports that lab-nas didn't come "
         "up. Undo.", "view-restic", "prestep:wake"),
        ("📈 @@MENU:view-notify@@ › ⚙️ Configure: turn on Prometheus metrics, then look at the file it writes "
         "(cat ~/.local/share/backupmanager/backupmanager.prom) — what a monitoring dashboard would read.",
         "view-notify", "prom"),
        ("Watch things like Uptime Kuma would: @@MENU:view-uptime@@ › ➕ Add a Monitor — a web page, "
         "http://lab-cloud:9000/minio/health/live, alert after 1 minute; and 🔍 Find Containers & VMs → watch labdb.",
         "view-uptime", "monitor:lab-cloud"),
        ("💥 › The cloud goes offline: about a minute later the inbox gets '🔴 … is down'. docker stop labdb does "
         "the same for the container. Undo / docker start labdb — and '🟢 … is back after …' arrives.",
         "view-uptime", ""),
        ("@@MENU:view-uptime@@ › ✅ What's Checked: untick labdb (paused, no alerts), then 📄 Health Report › Show "
         "it — monitors, backups and space in one text. Tick labdb again.", "view-uptime", ""),
        ("💥 › 🔒 Ransomware strikes /tank/data. Back up the tank job: a '🧐 Unusual backup' alert arrives (far more "
         "changed files than usual). 🔍 What changed between two backups shows the damage; ♻️ Restore the snapshot "
         "from before into a new folder and check the files are back.", "view-restic", ""),
        ("@@MENU:view-uptime@@ › 🌐 Status Web Page: it lists the ports in use here and suggests a free one. Type 22 "
         "(sshd listens there) and Save: it's refused, with the reason and a free port to use instead.",
         "view-uptime", ""),
        ("@@MENU:view-uptime@@ › 🌐 Status Web Page: switch it on (only this computer), then in a terminal: "
         "curl -u status:@@LABPW@@ http://localhost:8787/api/status — the JSON n8n or Home Assistant would read.",
         "view-uptime", "statusweb"),
        ("Apprise reaches 100+ services with one setting. Try it with the lab's inbox: Apprise URL  "
         "ntfy://lab-cloud:8080/lab-alerts  then 🧪 Send Test.", "view-notify", "apprise")]},
    {"id": "dr", "title": "Full disaster recovery", "where": "your computer → lab-main", "intro": 'The real test: lab-main is wiped, as if the disk died or it was stolen. You rebuild it from the backups, with only the recovery sheet and the passwords.',
     "tasks": [
        ("On YOUR computer, in the lab folder: ./lab-snapshot.sh before-dr", "view-home", ""),
        ("Good to know (on YOUR computer, not in the lab): @@MENU:view-rehearsal@@ does this for real — it rebuilds "
         "your own setup from your own backups in a sandbox VM cut off from your network, and checks that it works.",
         "view-home", ""),
        ("./lab-rebuild.sh main — lab-main is wiped, its disks too: a dead computer. (This window closes.)",
         "view-home", ""),
        ("On the fresh lab-main (🖥 Open lab-main), with only the recovery sheet and the passwords: restore the "
         "config backup, recreate the pool, restore the data, check that the jobs run. How long did it take — "
         "and what was missing from the sheet?", "view-cfgbak", "")]},
    {"id": "uninstall", "title": "Leave no trace: a clean uninstall", "where": "lab-main", "intro": 'backupmanager writes plain scripts, timers and cron lines. Removing it removes those — but never your backups.',
     "tasks": [
        ("@@MENU:view-updates@@ › 🧹 Uninstall…: read the script it shows, then run it (keep the settings). Every timer, script "
         "and cron line it made is gone; systemctl --user list-timers shows nothing of it.", "view-updates",
         "uninstalled"),
        ("Check that nothing you need went with it: the backups in lab-s3 and on lab-nas are all there (rclone ls "
         "lab-s3:backups | head). Start backupmanager-lab again — your jobs are still listed; saving one brings its "
         "files back. Tick when you've checked.", "view-home", "")]},
    {"id": "down", "title": "Clean up", "where": "your computer", "intro": 'Remove the lab VMs and their disks from your computer.',
     "tasks": [
        ("On your computer: 🧪 Practice Lab › 🧹 Remove the Lab (or ./lab-down.sh).", "view-home", "")]},
]
for _e in LAB_EXERCISES:
    _e["steps"] = "\n".join(f"• {t[0]}" for t in _e["tasks"]).replace("@@LABPW@@", LAB_PASSWORD) \
        .replace("@@STID@@", "<lab-main's Syncthing ID>")


LAB_NTFY_VERSION = "2.11.0"
LAB_NTFY_URL = "http://192.168.123.12:8080/lab-alerts"

# Simulated failures on lab-main (backupmanager-lab only). Every one is undone by "heal".
LAB_FAULTS = [
    ("usb-pull", "🔌 Pull out the USB drive", "lab-main-data3 disappears from the system, as if unplugged "
     "(the virtio device is unbound). Backups to /mnt/usb should refuse — the breadcrumbs notice."),
    ("disk-fail", "💀 A disk of the ZFS mirror dies", "lab-main-data2 vanishes: the pool 'tank' goes DEGRADED but "
     "keeps working on the other half. OS Error Alerts and Disk Health report it."),
    ("corrupt", "☢️ Silent corruption on a mirror disk", "64 MB of random data is written into the middle of "
     "lab-main-data2 (bit rot). Nothing notices — until a scrub finds and repairs it from the other half."),
    ("cloud-down", "☁️ The cloud goes offline", "lab-main can't reach MinIO (port 9000 on lab-cloud is blocked). "
     "Mounts hang or fail, the lab-s3 destination fails, overdue alerts follow. (Alerts on lab-cloud still work.)"),
    ("nas-down", "🖥 lab-nas goes offline", "Everything to lab-nas is blocked: SFTP syncs, borg over SSH and the "
     "config backup fail."),
    ("disk-full", "🧱 The USB drive fills up", "/mnt/usb is filled to the last megabyte. The next backup there fails "
     "with 'no space left'; OS Error Alerts warn about the full disk."),
    ("ransom", "🔒 Ransomware strikes /tank/data", "Every file in /tank/data is overwritten with random bytes and "
     "renamed *.locked, plus a ransom note — like the real thing. The next backup is 🧐 unusual (far more changed "
     "files and data): an alert says so. 🩹 Undo can't reverse it — restoring from a backup is the exercise."),
    ("heal", "🩹 Undo every simulated failure", "Plugs the disks back in, unblocks lab-cloud and lab-nas, deletes the "
     "fill file, brings the pool back (zpool online + clear) and mounts everything in fstab again."),
]

LAB_FAULT_SH = r'''#!/usr/bin/env bash
# backupmanager-lab: simulated failures on lab-main. Usage: lab-fault ACTION  (see LAB_FAULTS)
set -uo pipefail
[[ -f /etc/backupmanager-lab && "$(hostname)" == lab-main ]] || { echo "Only on the practice lab's lab-main."; exit 2; }
STATE=/run/bmlab-faults; mkdir -p "$STATE"
devof() {   # virtio device + block name of a lab disk, by serial
    for b in /sys/block/vd*; do
        [[ "$(cat "$b/serial" 2>/dev/null)" == "$1" ]] || continue
        echo "$(basename "$(readlink -f "$b/device")") $(basename "$b")"; return 0
    done; return 1
}
pull() {
    local s=$1 dv blk; read -r dv blk < <(devof "$s") || { echo "$s is already gone."; return 0; }
    { echo "$dv"; lsblk -nro MOUNTPOINT "/dev/$blk" | grep -v '^$'; } > "$STATE/unbound-$s"
    sync; echo "$dv" > /sys/bus/virtio/drivers/virtio_blk/unbind && echo "$s (/dev/$blk) pulled out."
}
block() { iptables -I OUTPUT -d "$1" $2 -m comment --comment bmlab -j REJECT && echo "$1 ${2:-} blocked."; }
case "${1:-}" in
    usb-pull)  pull lab-main-data3 ;;
    disk-fail) pull lab-main-data2 ;;
    corrupt)
        d=/dev/disk/by-id/virtio-lab-main-data2
        [[ -e $d ]] || { echo "lab-main-data2 isn't there (heal first)."; exit 1; }
        dd if=/dev/urandom of="$d" bs=1M seek=256 count=64 conv=notrunc,fsync status=none && \
            echo "64 MB of garbage written into lab-main-data2. Run a scrub to see ZFS find and fix it." ;;
    cloud-down) block 192.168.123.12 "-p tcp --dport 9000" ;;
    nas-down)   block 192.168.123.11 "" ;;
    disk-full)
        mountpoint -q /mnt/usb || { echo "/mnt/usb isn't mounted."; exit 1; }
        fallocate -l "$(( $(df -B1 --output=avail /mnt/usb | tail -1) - 1048576 ))" /mnt/usb/.bmlab-fill 2>/dev/null || \
            dd if=/dev/zero of=/mnt/usb/.bmlab-fill bs=1M status=none
        df -h /mnt/usb | tail -1 ;;
    heal)
        for f in "$STATE"/unbound-*; do
            [[ -f $f ]] || continue
            tail -n +2 "$f" | while read -r m; do umount -l "$m" 2>/dev/null; done   # the stale mount of the 'yanked' drive
            head -1 "$f" > /sys/bus/virtio/drivers/virtio_blk/bind 2>/dev/null; rm -f "$f"
            echo "${f##*/unbound-} plugged back in."
        done
        while iptables -S OUTPUT | grep -q 'bmlab'; do
            iptables -S OUTPUT | grep bmlab | head -1 | sed 's/^-A/-D/' | xargs iptables
        done; echo "lab-cloud and lab-nas reachable again."
        rm -f /mnt/usb/.bmlab-fill
        sleep 2; udevadm settle
        if command -v zpool >/dev/null && zpool list tank >/dev/null 2>&1; then
            zpool online tank /dev/disk/by-id/virtio-lab-main-data2 2>/dev/null
            zpool clear tank; zpool status -x tank
        fi
        mount -a 2>/dev/null; echo "Done." ;;
    ransom)
        [[ -d /tank/data ]] || { echo "/tank/data isn't there."; exit 1; }
        n=0
        while IFS= read -r -d '' f; do
            sz=$(stat -c %s "$f"); head -c "$(( sz > 0 ? sz : 16 ))" /dev/urandom > "$f.locked" && rm -f "$f"; n=$((n+1))
        done < <(find /tank/data -type f ! -name '*.locked' ! -name 'READ_ME_TO_RESTORE.txt' -print0)
        echo "Your files are encrypted. (Practice lab — restore them from a backup.)" > /tank/data/READ_ME_TO_RESTORE.txt
        echo "$n files 'encrypted' in /tank/data. Back up now to see the 🧐 unusual-backup alert, then restore." ;;
    status)
        ls "$STATE" 2>/dev/null | sed 's/^unbound-/pulled out: /'
        iptables -S OUTPUT | grep bmlab | sed 's/^/blocked: /'
        [[ -f /mnt/usb/.bmlab-fill ]] && echo "USB drive filled up" ;;
    *) echo "usage: lab-fault usb-pull|disk-fail|corrupt|cloud-down|nas-down|disk-full|ransom|heal|status"; exit 1 ;;
esac
'''


def lab_fault_run(action: str) -> tuple[bool, str]:
    """Run a simulated failure on lab-main. Refuses anywhere else (lab mode, VM + marker, host name)."""
    ok, why = lab_env_ok()
    if not (LAB_MODE and ok and socket.gethostname().split(".")[0] == "lab-main"):
        return False, f"Simulated failures only run in backupmanager-lab on lab-main ({why})."
    if action not in {a for a, _t, _d in LAB_FAULTS} | {"status"}:
        return False, f"Unknown failure: {action}"
    try:
        r = subprocess.run(["sudo", "-n", "bash", "-c", LAB_FAULT_SH, "lab-fault", action], capture_output=True,
                           text=True, timeout=120)
        return r.returncode == 0, (r.stdout + r.stderr).strip() or "Done."
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)



LAB_PROGRESS = CONFIG_DIR / "lab-progress.json"    # written by backupmanager-lab on lab-main, read by lab-guide.py

# Extra windows per exercise, opened on YOUR computer by lab-guide.py and closed when you move on:
# terminals: (lab VM, command shown in it — Ctrl+C gives a normal shell), gui: the desktop VM's screen
LAB_PHASE_WINDOWS: dict[str, dict] = {
    "ssh": {"terminals": [("nas", "echo 'This is lab-nas. Your key from lab-main appears here when you set it up:'; "
                                  "watch -n2 cat ~/.ssh/authorized_keys")]},
    "rclone": {"terminals": [("nas", "echo 'lab-nas: files written through the lab-sftp remote show up here'; "
                                     "watch -n3 'ls -la ~'")]},
    "sync": {"terminals": [("nas", "watch -n2 'tree -a -L 3 ~/sync 2>/dev/null || echo waiting for the first sync…'")]},
    "desktop": {"gui": True, "terminals": [("nas", "watch -n3 'tree -L 2 ~/backups 2>/dev/null || "
                                                   "echo waiting for the desktop backup…'")]},
    "backup": {"terminals": [("nas", "watch -n5 'du -sh ~/borg 2>/dev/null || echo no borg repository yet'")]},
    "deploy": {"terminals": [("nas", "echo 'lab-nas — its blank disks:'; lsblk -o NAME,SIZE,SERIAL,FSTYPE,MOUNTPOINT")]},
    "syncthing": {"terminals": [("nas", "echo 'lab-nas — type the Syncthing commands from the instructions here "
                                        "(Ctrl+C stops the file watch below first).'; watch -n3 'ls -la ~/Sync 2>/dev/null "
                                        "|| echo no ~/Sync here yet'")]},
    "replicate": {"terminals": [("nas", "echo 'lab-nas — make the pool here first (Ctrl+C, then the commands), "
                                        "then watch the replicas arrive:'; watch -n3 'zfs list -t all -r backup "
                                        "2>/dev/null || echo no pool named backup yet'")]},
    "restserver": {"terminals": [("nas", "watch -n3 'sudo du -sh /srv/restic/* 2>/dev/null || "
                                         "echo waiting for the first backup to the rest-server…'")]},
    "faults": {"terminals": [("main", "echo 'lab-main — pool and drives, live:'; "
                                      "watch -n3 'zpool status -x; echo; lsblk -o NAME,SIZE,SERIAL,MOUNTPOINT'")]},
}

LAB_TERM_SRC = r'''
def term_cmd(title, argv):
    """A new terminal window running argv (None if there's no graphical session or no terminal program)."""
    import os, shutil
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    de = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    order = ["kitty", "alacritty", "foot", "wezterm", "konsole", "xfce4-terminal", "mate-terminal",
             "gnome-terminal", "xterm", "x-terminal-emulator"]
    for want, first in (("gnome", "gnome-terminal"), ("kde", "konsole"), ("xfce", "xfce4-terminal"),
                        ("mate", "mate-terminal")):
        if want in de:
            order.remove(first)
            order.insert(0, first)
    t = {"kitty": ["kitty", "--title", title], "alacritty": ["alacritty", "--title", title, "-e"],
         "foot": ["foot", "--title", title], "wezterm": ["wezterm", "start", "--"],
         "konsole": ["konsole", "-p", "tabtitle=" + title, "-e"],
         "xfce4-terminal": ["xfce4-terminal", "--disable-server", "--title=" + title, "-x"],
         "mate-terminal": ["mate-terminal", "--disable-factory", "--title=" + title, "-x"],
         "gnome-terminal": ["gnome-terminal", "--wait", "--title=" + title, "--"],
         "xterm": ["xterm", "-T", title, "-e"], "x-terminal-emulator": ["x-terminal-emulator", "-T", title, "-e"]}
    for name in order:
        if shutil.which(name):
            return t[name] + list(argv)
    return None
'''
exec(LAB_TERM_SRC)   # defines term_cmd() here too (the same code goes into lab-guide.py)


def lab_guide_py() -> str:
    ips = {n: f"{LAB_NET}.{ip}" for n, ip, _d in LAB_ALL_VMS}
    return ('#!/usr/bin/env python3\n'
            '"""backupmanager practice lab — the instructions window.\n\n'
            'Runs on YOUR computer next to the lab. It follows backupmanager-lab on lab-main, shows the current step,\n'
            'and opens (and closes again) the extra windows a phase needs: SSH terminals to the other lab VMs and the\n'
            'desktop VM\'s screen. Ctrl+C closes it and every window it opened."""\n'
            'import json, os, shutil, signal, subprocess, sys, textwrap, time\n'
            + LAB_TERM_SRC + '\n'
            f'IPS = {json.dumps(ips)}\n'
            f'PROGRESS = "~/.config/backupmanager/{LAB_PROGRESS.name}"\n' + r'''
HERE = os.path.dirname(os.path.abspath(__file__))
SSH = ["ssh", "-i", os.path.join(HERE, "id_lab"), "-o", "UserKnownHostsFile=" + os.path.join(HERE, "known_hosts"),
       "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=5"]
windows = {}     # key -> Popen


def fetch():
    try:
        r = subprocess.run(SSH + ["-o", "BatchMode=yes", "lab@" + IPS["main"], "cat " + PROGRESS],
                           capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def close(key):
    p = windows.pop(key, None)
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass


def open_window(key, argv):
    try:
        windows[key] = subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
    except OSError:
        pass


def sync_windows(p, notes):
    want = {}
    for host, cmd in p.get("terminals") or []:
        if host not in IPS:
            continue
        argv = term_cmd("lab-" + host + " (lab guide)", SSH + ["-t", "lab@" + IPS[host],
                                                                (cmd + "; " if cmd else "") + "exec bash -l"])
        if argv is None:
            notes.append("In another terminal:  " + os.path.join(HERE, "lab-ssh.sh") + " " + host)
            continue
        want["ssh:" + host + ":" + cmd] = argv
    if p.get("gui"):
        if shutil.which("virt-viewer") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            subprocess.run(["virsh", "-c", "qemu:///system", "start", "lab-desktop"], capture_output=True)
            want["gui"] = ["virt-viewer", "-c", "qemu:///system", "--wait", "--reconnect", "lab-desktop"]
        else:
            notes.append("The desktop VM: open it with  virt-viewer -c qemu:///system lab-desktop  "
                         "(or virt-manager)")
    for key in list(windows):          # this phase is over: close what it opened
        if key not in want:
            close(key)
    for key, argv in want.items():     # (a window you closed yourself stays closed until the next phase)
        if key not in windows:
            open_window(key, argv)


def draw(p, notes):
    w = max(40, shutil.get_terminal_size().columns - 2)
    out = ["\033[2J\033[H"]
    if not p:
        out.append("🧪 backupmanager practice lab\n\nWaiting for backupmanager-lab on lab-main…\n"
                   "(start it with 🖥 Open lab-main, or ./lab-ssh.sh main backupmanager-lab)")
    else:
        out.append("\033[1m🧪 Lab %d/%d: %s\033[0m\n" % (p["pos"] + 1, p["total"], p["title"]))
        out.append("\033[2m%s\033[0m\n\n" % p.get("where", ""))
        if p.get("intro"):
            out.append("%s\n\n" % p["intro"])
        for st in p.get("steps", []):
            mark = "✅" if st["done"] else ("👉" if st["current"] else "⬜")
            body = textwrap.fill(st["text"], w - 4, subsequent_indent="    ")
            out.append(("\033[1m" if st["current"] else "") + mark + " " + body + "\033[0m\n\n")
        if p.get("finished"):
            out.append("\033[32mThis exercise is finished — ▶▶ in backupmanager-lab for the next one.\033[0m\n\n")
        opened = [k.split(":")[1] for k in windows if k.startswith("ssh:")] + (["desktop screen"] if "gui" in windows else [])
        if opened:
            out.append("\033[2mOpen for this exercise: " + ", ".join("lab-" + o if o != "desktop screen" else o
                                                                     for o in opened) + " — closed when you move on.\033[0m\n")
    for n in notes:
        out.append("\n" + textwrap.fill(n, w) + "\n")
    out.append("\n\033[2mCtrl+C closes this window and the ones it opened.\033[0m")
    sys.stdout.write("".join(out))
    sys.stdout.flush()


def main():
    last = None
    try:
        while True:
            p = fetch()
            notes = []
            if p:
                sync_windows(p, notes)
            key = json.dumps(p, sort_keys=True) + "|".join(notes) + str(sorted(windows))
            if key != last:
                draw(p, notes)
                last = key
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        for k in list(windows):
            close(k)


if __name__ == "__main__":
    main()
''')


_LAB_STID = {"id": ""}   # lab-main's Syncthing device ID, once it's running (filled in by the guide's checks)


def lab_text(text: str) -> str:
    """A step's text with the menu paths of today's menu, the lab password (a throw-away lab password, shown on
    purpose) and lab-main's Syncthing ID filled in."""
    text = menu_paths_in(text)
    return (text.replace("@@LABPW@@", lab_password() or "(in the lab folder on your computer: lab-password)")
            .replace("@@STID@@", _LAB_STID["id"] or "<lab-main's ID — ▶ Install & Start Syncthing first>"))


def lab_has_desktop() -> bool:
    try:
        return "desktop=1" in LAB_MARKER.read_text()
    except OSError:
        return False



def lab_check(cid: str, state: dict) -> bool:
    """Has this lab step been done? (Only reads — never changes anything.)"""
    def ssh_ok(host: str, cmd: str = "true") -> bool:
        return _run_quiet(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o",
                           "StrictHostKeyChecking=accept-new", f"lab@{host}", cmd], timeout=15)[0] == 0
    kind, _s, arg = cid.partition(":")
    try:
        if kind == "started":
            return True
        if kind == "ssh":
            return ssh_ok(arg)
        if kind == "remote":
            return arg in {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        if kind == "crypt":
            return any(t.startswith(arg + ":") for t in crypt_wrappers().values())
        if kind == "sftp":     # an SFTP remote to this lab VM, whatever it was named
            ip = f"{LAB_NET}.{dict((n, i) for n, i, _d in LAB_ALL_VMS).get(arg.removeprefix('lab-'), '')}"
            return any(c.get("type") == "sftp" and c.get("host") in (arg, ip) for c in rclone_config_dump().values())
        if kind == "mount":
            return any(arg in (m.get("remote", "") + " " + m.get("mount_point", "")) for m in state.get("mounts", []))
        if kind == "zpool":
            return arg in _run_quiet(["zpool", "list", "-H", "-o", "name"], timeout=15)[1].split()
        if kind == "zfs":
            return _run_quiet(["zfs", "list", "-H", arg], timeout=15)[0] == 0
        if kind == "snapsched":
            return bool(state.get("snapshot_jobs"))
        if kind == "ismount":
            return os.path.ismount(arg)
        if kind in ("sync", "bisync"):
            return any(any(arg in d for d in sync_dests(j)) and (kind == "sync" or j.get("mode") == "bisync")
                       for j in state.get("syncs", []))
        if kind == "restic":
            return any(any(arg in r["repo"] for r in restic_repos(j)) for j in state.get("restic_jobs", []))
        if kind == "restic-ran":
            return any(last_backup_results("restic", j)["last_success"] for j in state.get("restic_jobs", []))
        if kind == "borg":
            return any(j.get("engine") == "borg" and arg in j.get("repo", "") for j in state.get("backup_jobs", []))
        if kind == "docker":
            return arg in _run_quiet(["docker", "ps", "--format", "{{.Names}}"], timeout=15)[1].split()
        if kind == "dbdump":
            return bool(db_dump_steps(state))
        if kind == "nasfile":
            return ssh_ok("lab-nas", "test -f ~/backupmanager.py")
        if kind == "nasbtrfs":
            return ssh_ok("lab-nas", "findmnt -n -t btrfs /srv/backup >/dev/null")
        if kind == "secsimple":
            return not any(r["action"].split(":")[0] in SEC_SAFE_ACTIONS for r in sec_checks(state))
        if kind == "appendonly":
            return any(r.get("append_only") for j in state.get("restic_jobs", []) for r in restic_repos(j))
        if kind == "cfgbak":
            return bool(state.get("cfgbak_jobs"))
        if kind == "nas":
            return ssh_ok("lab-nas", arg)
        if kind == "stmain":
            return bool(syncthing_status().get("id"))
        if kind == "stshared":
            st = syncthing_status()
            return any(any(d.get("deviceID") != st["id"] for d in f.get("devices") or []) for f in st["folders"])
        if kind == "restsrv":
            return bool(state.get("rest_servers"))
        if kind == "merged":
            tank = [j for j in state.get("restic_jobs", []) if any("/tank/data" in x for x in job_sources(j))]
            return len(tank) == 1 and len(restic_repos(tank[0])) >= 3
        if kind == "prestep":
            return any(st.get("type") == arg for _k, j in all_jobs(state) for st in j.get("pre_steps") or [])
        if kind == "monitor":
            return any(arg in m.get("target", "") for m in state.get("monitors", []))
        if kind == "prom":
            return Path(os.path.expanduser(notify_cfg(state).get("prom_path") or str(PROM_FILE))).exists()
        if kind == "apprise":
            return bool(notify_secrets().get("apprise_urls"))
        if kind == "statusweb":
            return bool(status_cfg(state)["enabled"])
        if kind == "pwpage":
            return bool(state.get("pw_page_made"))
        if kind == "uninstalled":
            return not uninstall_plan(state)["user_units"]
        if kind == "ntfy":
            return any(h in notify_cfg(state).get("ntfy_url", "") for h in ("lab-cloud", "192.168.123.12"))
        if kind == "osalerts":
            return bool(os_alerts_settings(state).get("enabled"))
        if kind == "drsheet":
            return bool(list(Path.home().glob("backupmanager-recovery-sheet-*.html")))
    except Exception:  # noqa: BLE001
        return False
    return False


def lab_readme(distro: str = "ubuntu") -> str:
    pk = " ".join(LAB_PACKAGES[distro])
    ex = "\n\n".join(f"### {i + 1}. {e['title']}  _( {e['where']} )_\n\n" +
                     (f"_{e['intro']}_\n\n" if e.get("intro") else "") + menu_paths_in(e["steps"])
                     for i, e in enumerate(LAB_EXERCISES))
    return f"""# backupmanager practice lab

Three throw-away virtual machines to learn on — nothing here touches your real computer's disks, cloud
accounts or backups.

| VM | address | extra blank disks | for |
|---|---|---|---|
| lab-main | {LAB_NET}.10 | 3 | the 'new computer' you set up from scratch (ZFS mirror + a pretend USB drive) |
| lab-nas | {LAB_NET}.11 | 2 | a second computer: SSH, Btrfs RAID1, borg and SFTP target |
| lab-desktop (optional) | {LAB_NET}.13 | – | a graphical client computer (Xfce); its screen opens in its exercise |
| lab-cloud | {LAB_NET}.12 | 1 | the pretend cloud: MinIO (S3), buckets `backups` and `locked` (Object Lock); and the alert inbox (ntfy, http://{LAB_NET}.12:8080/lab-alerts) |

User `lab` on every VM. One simple password for everything in the lab: the one in `lab-password` (`backuplab123` for labs built from 2026.12.07 on). The SSH key is in `id_lab`.

## Prerequisites (libvirt / KVM)

- Debian / Ubuntu: `sudo apt install qemu-system-x86 qemu-utils libvirt-daemon-system virtinst`
- Fedora: `sudo dnf install @virtualization`
- Arch: `sudo pacman -S qemu-full libvirt virt-install dnsmasq` then `sudo systemctl enable --now libvirtd`
- Then: `sudo usermod -aG libvirt $USER`, log out and back in.
- About 8 GB RAM free (3 × 2 GB) and 40 GB disk (the disks are thin — they grow as used).

## Build, use, remove

    ./lab-up.sh            # builds the lab (downloads the image once); safe to run again
    ./lab-ssh.sh main      # log in (also: nas, cloud)
    ./lab-snapshot.sh NAME # snapshot all three; --revert NAME, --list
    ./lab-rebuild.sh main  # wipe one VM back to blank (the disaster drill)
    ./lab-down.sh          # remove everything (--all: also the downloaded image)
    python3 lab-guide.py   # the instructions window (🖥 Open lab-main starts it for you)

`lab-guide.py` runs on your computer next to the lab: it shows the step you're on in backupmanager-lab, and opens
the windows each phase needs — a terminal on lab-nas while you set up SSH, SFTP, syncs and backups to it, the
desktop VM's screen for the desktop exercise — and closes them again when you move on.

## Without libvirt (VirtualBox, Proxmox, VMware, Hyper-V, UTM…)

1. Make a private network (VirtualBox: NAT Network; Proxmox: a Linux bridge with NAT) and give the VMs the
   addresses above (static, or DHCP reservations).
2. Create three VMs from the {LAB_IMAGES[distro][0]} server installer: 2 vCPU, 2 GB RAM, a 20 GB system disk,
   plus 3 / 2 / 1 extra 5 GB blank disks as in the table. Create the user `lab` with sudo and SSH enabled.
3. On lab-main and lab-nas: `sudo apt install {pk}` and add the three addresses to /etc/hosts.
4. On lab-cloud, install MinIO — the steps are in `user-data-cloud.yaml` (the `runcmd` part, run them with
   sudo; put the `write_files` contents in place first).
5. Copy backupmanager.py to lab-main, and mark the three VMs as lab VMs — the guided version refuses to start
   anywhere else:
       echo lab-main | sudo tee /etc/backupmanager-lab      (lab-nas / lab-cloud on the others)
       printf '#!/bin/sh\nexec "$HOME/backupmanager.py" --lab "$@"\n' | sudo tee /usr/local/bin/backupmanager-lab
       sudo chmod 755 /usr/local/bin/backupmanager-lab
   Then start it on lab-main with `backupmanager-lab`. Take a VM snapshot of all three before the
   disaster-recovery exercise.

The cloud-init files (`user-data-*.yaml`) are the exact recipe — they're readable on their own.

## Exercises

On lab-main, run **`backupmanager-lab`** — the guided version of backupmanager (the same program, started
with `--lab`). A panel on the right walks you through these steps one by one, takes you to the right page,
and ticks steps off by checking that they're really done. It shows only the pages the exercises use, and it
refuses to start anywhere but a practice-lab VM (a virtual machine with /etc/backupmanager-lab), so nothing
it teaches — formatting disks, building pools, wiping a machine — can reach a real computer.

{ex}
"""


