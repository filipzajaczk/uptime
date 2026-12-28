#!/bin/bash
# Montuje drugi dysk w /srv/data. Zamontowanego dysku nie formatuje.
set -euo pipefail
mount_point=/srv/data

if findmnt -n "$mount_point" >/dev/null 2>&1; then
  echo "MOUNTED $(findmnt -n -o SOURCE "$mount_point")"
  exit 0
fi

root_source=$(findmnt -n -o SOURCE /)
root_pk=$(lsblk -no PKNAME "$root_source" | head -n 1)
candidate=""
while read -r name; do
  [ -n "$name" ] || continue
  [ "$name" = "$root_pk" ] && continue
  case "$name" in
    sr*|loop*|zd*) continue ;;
  esac
  if findmnt -n "/dev/$name" >/dev/null 2>&1; then
    continue
  fi
  if lsblk -n -o TYPE "/dev/$name" | grep -q part; then
    continue
  fi
  candidate=$name
  break
done < <(lsblk -dn -o NAME)

if [ -z "$candidate" ]; then
  echo "NO_SCSI1"
  exit 0
fi

dev="/dev/$candidate"
fstype=$(blkid -o value -s TYPE "$dev" || true)
if [ -n "$fstype" ]; then
  src=$dev
else
  apt-get update
  apt-get install -y --no-install-recommends parted e2fsprogs
  parted -s "$dev" mklabel gpt mkpart primary ext4 1MiB 100%
  udevadm settle
  src="${dev}1"
  mkfs.ext4 -F -L data "$src"
fi

mkdir -p "$mount_point"
if ! grep -qE "[[:space:]]${mount_point}[[:space:]]" /etc/fstab; then
  echo "LABEL=data $mount_point ext4 defaults,nofail 0 2" >> /etc/fstab
fi
mount "$mount_point"
echo "CHANGED $src"
