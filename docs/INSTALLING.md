# Installing Linux with backups in mind

The best moment to make backups easy is **while you install**. One choice in the installer decides whether your computer can take
a *snapshot*: a frozen picture of all your files at one moment, made in a second. A backup made from a snapshot never catches a
database or a folder halfway through a change. Without one, files are read one by one while they keep changing.

Changing that choice later usually means wiping the disk. So this page is about the few minutes in the installer that matter.

**Jump to:** [Ubuntu](#ubuntu) · [Debian](#debian) · [Fedora](#fedora) · [Arch Linux](#arch-linux) · [Check it](#check-it-after-the-install)

> **What backupmanager does with it today:** backups from a snapshot work on **ZFS**, for folders like `/home` or
> `/var`, not for the whole of `/` at once. LVM and Btrfs are planned next.

## Before you start

- **Installing erases the disk.** Copy everything you want to keep to another disk first, and open a few files there to check.
- **On a laptop, turn on encryption.** If it's stolen, nobody can read your files.
- **Write the encryption passphrase down**, somewhere that isn't this computer. Without it, nobody can open the disk again, you included.

## The short version

| System | Choose this | Extra work |
|---|---|---|
| **Ubuntu** | LVM, or the encrypted choice (it uses LVM too) | Two commands right after the install |
| **Debian** | Guided, encrypted LVM | Type `85%` at one question |
| **Fedora** | What it already offers (Btrfs) | None |
| **Arch Linux** | btrfs, with subvolumes | None |

## The three layouts that can take snapshots

| Layout | What it is | Watch out for |
|---|---|---|
| **LVM** | A layer under the ordinary ext4 file system | Needs **free space set aside**. We leave 15 % |
| **Btrfs** | A file system with snapshots built in | Nothing to set aside, but a nearly full disk causes trouble sooner |
| **ZFS** | File system and disk manager in one; notices damaged files | Uses more memory. Ubuntu's installer calls it *experimental* |

A plain ext4 disk, which is Ubuntu's and Debian's first choice, can't take any.

**A snapshot is not a backup.** It lives on the same disk and dies with it. It only makes the backup better.

**Automatic or by hand?** Take the automatic way unless you have a reason not to, such as another system on the same disk. The
"by hand" parts below use an **empty disk**. Sharing a disk with Windows or another Linux isn't covered here.

---

## Ubuntu

*Tested on Ubuntu Desktop 26.04.1: every way below was installed and started, and a deleted file was read back from a snapshot. (With
encrypted ZFS we took the snapshot and looked inside, without deleting a file first.)*

### Automatic: LVM

Ubuntu gives LVM the whole disk and leaves nothing free. So you make some room right after the install, while the new system is
still empty.

1. On **Disk setup**, choose **Erase disk and install Ubuntu**.
2. On **Encryption and file system**, choose one:
   - **Encrypt with a passphrase**: for a laptop. It uses LVM as well.
   - **Advanced options → Use LVM without encryption**: for a computer that stays at home.

   ![Encrypt with a passphrase chosen](images/installing/ubuntu-encrypt-choice.png)

   ![Use LVM without encryption, under Advanced options](images/installing/ubuntu-lvm-choice.png)

3. Go on with the install. At **Ubuntu is installed and ready to use**, choose **Continue testing**, *not* Restart now.

   ![The last screen, with Continue testing and Restart now](images/installing/ubuntu-continue-testing.png)

4. Press **Ctrl + Alt + T** for a terminal. First let go of the new system's disk:

   ```
   sudo umount -R /target
   ```

5. Then make the system 85 % of the space, so 15 % stays free for snapshots. It's the same command with and without encryption:

   ```
   sudo lvreduce --resizefs --extents 85%VG ubuntu-vg/ubuntu-lv
   ```

   **Don't leave out `--resizefs`.** It shrinks the file system together with the space it sits in. Without it, the new system is
   damaged. Wait for **successfully resized**.

   ![The terminal, ending in "successfully resized"](images/installing/ubuntu-lvm-shrink.png)

6. Type `sudo vgs`. The number under **VFree** is your room for snapshots, and it's no longer 0.

   ![vgs showing free space](images/installing/ubuntu-lvm-free.png)

7. Turn the computer off with the power menu at the top right, and take the USB stick out when it asks.

**Only do this on a fresh install.** If it goes wrong now, you install again and lose nothing. On a computer you already use, make
a backup first.

### Automatic: ZFS, with no terminal

Choose **Advanced options → Use ZFS without encryption**, or **Encrypt with a passphrase using ZFS** for a laptop. That's all.
Ubuntu marks both as *Experimental*. backupmanager can already back up folders like
`/home` from its snapshots.

![Use ZFS without encryption chosen](images/installing/ubuntu-zfs-choice.png)

### By hand: Btrfs

Ubuntu's manual screen offers no LVM, no ZFS and **no encryption**. Btrfs is the one way to snapshots there.

> ⚠️ **Don't use this way if you want encryption.** On 26.04.1, manual installs aren't encrypted. Take an automatic way instead, and
> [check yours](#check-it-after-the-install).

1. On **Disk setup**, choose **Manual installation**.
2. If the disk has old partitions, select the disk and choose **New partition table**. *This erases it.*
3. Under **Device for boot loader installation**, pick your disk. Ubuntu makes the small start-up partition (`/boot/efi`) itself.

   ![The start-up partition, made by itself](images/installing/ubuntu-manual-boot.png)

4. Select **Free space**, press **+**, and fill in: size as it is, **Used as: Btrfs**, **Mount point: `/`**.

   ![The new partition: Btrfs, mounted at /](images/installing/ubuntu-manual-btrfs.png)

5. Your list should look like this. Choose **Next** and go on as usual.

   ![The finished list](images/installing/ubuntu-manual-done.png)

### Older Ubuntu, Mint, Zorin OS, Pop!_OS

*Not tested by us.* Look for LVM, ZFS or "advanced" on the disk step. After an LVM install, `sudo vgs` shows whether there is free
space.

---

## Debian

*Tested on Debian 13.8 with the graphical installer: encrypted LVM and the by-hand way were installed, started, and a deleted file was
read back from a snapshot. Debian 12 wasn't tested.*

### Automatic: LVM

1. On **Partition disks**, choose **Guided - use entire disk and set up encrypted LVM**. Without encryption, choose the line that
   ends in **set up LVM**.

   ![The partitioning methods](images/installing/debian-method.png)

2. Choose the disk, then **All files in one partition**. Say **Yes** to writing the changes.
3. With encryption, Debian first fills the disk with random data. That can take hours on a big disk. **Cancel** skips only that
   step: the disk is still encrypted, but traces of old files may stay on it. On a new disk, skipping is fine.
4. Now the question that matters, **Amount of volume group to use**. Type **`85%`** instead of the whole size.

   ![85% typed in](images/installing/debian-85-percent.png)

5. Check the overview, choose **Finish partitioning and write changes to disk**, then **Yes**.

   ![The overview after the guided way](images/installing/debian-guided-result.png)

### By hand: LVM

The steps below don't encrypt. Use the automatic way for a laptop.

1. Choose **Manual**, select your disk, and say **Yes** to a new empty partition table. *This erases the disk.*
2. **The start-up partition:** select **FREE SPACE → Create a new partition**, size `1 GB`, at the **Beginning**. Set **Use as** to
   **EFI System Partition**, then **Done setting up the partition**.
3. **The rest:** select the big **FREE SPACE → Create a new partition**, keep the whole size, and set **Use as** to **physical volume
   for LVM**. Done.

   ![The Use as list](images/installing/debian-manual-use-as.png)

4. Choose **Configure the Logical Volume Manager** and say **Yes**. *From here it's written to the disk.*
5. **Create volume group**, name it `vg0`, and tick **only the big partition**. The start-up partition is first in the list: leave
   it alone.

   ![Only the big partition ticked](images/installing/debian-manual-vg.png)

6. **Create logical volume** twice:
   - `root`, with about 80 % of the space
   - `swap`, with 2 to 4 GB

   **Leave the rest unused.** That's the room for snapshots. Then **Finish**.
7. Select the line under **LV root**: **Use as: Ext4**, **Mount point: `/`**, done. Select the line under **LV swap**: **Use as: swap
   area**, done.
8. It should look like this. Choose **Finish partitioning and write changes to disk**, then **Yes**.

   ![The finished overview](images/installing/debian-manual-done.png)

---

## Fedora

*Tested on Fedora Workstation 45: the encrypted way and the by-hand way were installed, started, and a deleted file was read back from a
snapshot.*

### Automatic: Btrfs

Fedora already uses Btrfs, with separate parts (*subvolumes*) for the system and for your files.

1. On **Installation method**, choose **Use entire disk**.

   ![The installation method](images/installing/fedora-method.png)

2. On **Storage configuration**, tick **Encrypt my data** for a laptop, and type a passphrase.

   ![Encrypt my data, with a passphrase](images/installing/fedora-encrypt.png)

3. The review lists everything it will do. With encryption on, the two big lines say **encrypt**.

   ![The review page](images/installing/fedora-review.png)

**A bonus of this layout:** if you ever have to install again, Fedora's installer offers **Reinstall Fedora**, which keeps the files
in your home folder. Make a backup first all the same.

### By hand: Btrfs

> ⚠️ **In Fedora's storage editor, every change happens at once. There is no undo** and no final "are you sure?".

1. On **Installation method**, click the link at the bottom: **use the storage editor**. Then **Launch storage editor**.
2. In the **⋮** menu of your disk, choose **Create partition table → Initialize**. *This erases the disk.*
3. In the **⋮** menu of **Free space**, choose **Create partition**, three times:

   | | Type | Mount point | Size |
   |---|---|---|---|
   | Start-up | EFI system partition | fills itself in | 1 GB |
   | Boot | EXT4 | `/boot` | 2 GB |
   | Everything else | BTRFS | **leave empty** | the rest |

   ![The start-up partition](images/installing/fedora-manual-efi.png)

   The last one has an **Encryption** choice. We didn't test it: for an encrypted laptop, take the automatic way.
4. In the **⋮** menu of **top-level**, choose **Create subvolume**, twice: name `root` with mount point `/`, and name `home` with mount
   point `/home`.

   ![The root subvolume](images/installing/fedora-manual-subvolume.png)

5. It should look like this. Choose **Return to installation**. Fedora checks the layout and says **Detected valid storage layout**.

   ![The finished layout](images/installing/fedora-manual-done.png)

---

## Arch Linux

*Tested on the December 2026 image with archinstall 4.5: the encrypted way was installed, started, and a deleted file was read back from a
snapshot. Of the by-hand way, the disk setup was tested the same way, but not the rest of the install.*

### With archinstall

1. Open **Disk configuration → Partitioning → Use a best-effort default partition layout** and pick your disk with the space bar.
2. Choose **btrfs**, then **Yes** to subvolumes, then **Use compression**. Don't choose *Disable Copy-on-Write*: Btrfs then no longer
   notices damaged files.

   ![The layout archinstall makes](images/installing/arch-layout.png)

3. **For encryption**, open **Disk encryption**, choose **LUKS** and set the password. Then open **Partitions** and **tick the
   partition with the space bar**.

   ![The partition ticked](images/installing/arch-encrypt-tick.png)

   > ⚠️ **The tick isn't there by itself.** Without it, archinstall drops the encryption and says nothing.

4. Before you install, check that **Disk encryption** says **Partitions: 1 selected**. On the main menu, **Install** must list
   **"LUKS" encryption** too.

   ![Encryption set, 1 partition selected](images/installing/arch-encrypt-done.png)

### By hand

This makes the same layout, with encryption. **Check the disk's name first** with `lsblk`: ours is `/dev/vda`. Yours may be `/dev/sda`
(then `sda1`, `sda2`) or `/dev/nvme0n1` (then `nvme0n1p1`, `nvme0n1p2`). **The first command erases that disk.**

```
sgdisk --zap-all /dev/vda
sgdisk -n 1:0:+1G -t 1:ef00 -n 2:0:0 -t 2:8309 /dev/vda

cryptsetup luksFormat /dev/vda2
cryptsetup open /dev/vda2 root

mkfs.fat -F 32 /dev/vda1
mkfs.btrfs /dev/mapper/root

mount /dev/mapper/root /mnt
btrfs subvolume create /mnt/@ /mnt/@home /mnt/@log /mnt/@pkg
umount /mnt

mount -o subvol=@,compress=zstd /dev/mapper/root /mnt
mount --mkdir -o subvol=@home,compress=zstd /dev/mapper/root /mnt/home
mount --mkdir -o subvol=@log,compress=zstd /dev/mapper/root /mnt/var/log
mount --mkdir -o subvol=@pkg,compress=zstd /dev/mapper/root /mnt/var/cache/pacman/pkg
mount --mkdir /dev/vda1 /mnt/boot
```

Check it with `lsblk`, then go on with the Arch Wiki's installation guide. An encrypted disk also needs a setting in the boot loader
and the start-up image: follow *dm-crypt/Encrypting an entire system* there.

![The finished layout in lsblk](images/installing/arch-by-hand.png)

---

## Check it after the install

Open a terminal in the new system:

| To see | Type | Good |
|---|---|---|
| **Is it encrypted?** | `lsblk -f` | A line with `crypto_LUKS` |
| …on Ubuntu with ZFS | `zfs get encryption rpool` | Anything but `off` |
| **Room for LVM snapshots?** | `sudo vgs` | **VFree** isn't 0 |
| **Is it Btrfs?** | `findmnt -no FSTYPE /` | `btrfs` |

Always do the first check if you wanted encryption. If the computer doesn't ask for a passphrase when it starts, look again.
(Ubuntu's *hardware-backed encryption* is an exception: it unlocks by itself.)

Then, the three minutes that make it worth it:

1. **Install backupmanager** and run **🚀 Set Up a Backup**. Put the first copy on a **different disk** or another computer.
2. Let it make its **config backup** and **restore kit**, so this computer can be rebuilt even without the app.
3. **Get one file back**, just to see that it works.

---

## Sources

**Our own tests**, 18 December 2026, in virtual machines with a 25 GB disk and UEFI: Ubuntu Desktop 26.04.1, Debian 13.8, Fedora Workstation
45, Arch Linux 2026.12.01 (archinstall 4.5). All screenshots are ours, and so are the encryption warnings.

**Our own rule of thumb:** leaving 15 % free for LVM snapshots. No project gives that number. A snapshot needs room for whatever changes
while it exists, so a busy server may want more.

**Official documentation** (read in December 2026)
- Ubuntu, *Advanced disk setup features* (24.04):
  https://documentation.ubuntu.com/desktop/en/24.04/reference/advanced-disk-setup-features/
- Debian, *Installation Guide* (trixie): https://www.debian.org/releases/trixie/amd64/
- Fedora, *Disk Configuration*: https://docs.fedoraproject.org/en-US/workstation-docs/disk-config/
- Fedora, *Make Btrfs the default file system for desktop variants*: https://fedoraproject.org/wiki/Changes/BtrfsByDefault
- Arch Linux, archinstall manual page: https://man.archlinux.org/man/archinstall.1.en

**Community pages**
- Arch Wiki, *Btrfs* (switching off copy-on-write also switches off checksums): https://wiki.archlinux.org/title/Btrfs
- Ubuntu Discourse, a user's thread on the manual install having no encryption since 24.04:
  https://discourse.ubuntu.com/t/are-there-or-might-there-be-plans-to-bring-back-full-disk-encryption-for-partitions-for-manual-installation-on-ubuntu/60713

**Not checked yet:** the rest of a by-hand Arch install; Ubuntu 22.04 and 24.04; Debian 12; Mint, Zorin OS and Pop!_OS; encryption in Fedora's storage
editor; Debian's automatic LVM without encryption. Corrections are welcome.
