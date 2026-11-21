#!/usr/bin/env bash
# Native setup for Ubuntu-based Mint 21/22 and Ubuntu 22.04/24.04.
set -euo pipefail
cd "$(dirname "$0")/.."
project_root="$PWD"
if [ "$EUID" -eq 0 ]; then
  echo 'Run as your normal user; the script requests sudo only where needed.' >&2
  exit 2
fi
. /etc/os-release
case "${ID:-}:${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}" in
  linuxmint:jammy|ubuntu:jammy) base_release=22.04 ;;
  linuxmint:noble|ubuntu:noble) base_release=24.04 ;;
  *) echo 'Supported targets: Ubuntu-based Mint 21/22 or Ubuntu 22.04/24.04. LMDE and other releases need manual validation.' >&2; exit 2 ;;
esac
sudo -v
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip python3-dev python3-setuptools \
  build-essential iproute2 iputils-ping iperf3 iw kmod openvswitch-switch
# Some kernels include hwsim in linux-modules and have no -extra package.
# Check the installed module before requesting a release-specific package.
kernel_release="$(uname -r)"
if ! modinfo -k "$kernel_release" mac80211_hwsim >/dev/null 2>&1; then
  module_package="linux-modules-extra-$kernel_release"
  if ! apt-cache show "$module_package" >/dev/null 2>&1; then
    echo "mac80211_hwsim is missing for kernel $kernel_release, and $module_package is unavailable." >&2
    echo 'Install a supported Mint/Ubuntu kernel with matching wireless modules, reboot into it, then retry.' >&2
    exit 2
  fi
  sudo apt-get install -y "$module_package"
  if ! modinfo -k "$kernel_release" mac80211_hwsim >/dev/null 2>&1; then
    echo "Installed $module_package, but mac80211_hwsim is still missing for kernel $kernel_release." >&2
    exit 2
  fi
fi
sudo modprobe mac80211_hwsim radios=0
sudo systemctl start openvswitch-switch
bash scripts/setup-dev.sh
mkdir -p var/deps
chmod g+s var
if [ ! -f var/emulator-installed ]; then
  # Separate environment keeps upstream numpy<2 away from the dashboard venv.
  python3 -m venv --system-site-packages .emulator-venv
  .emulator-venv/bin/python -m pip install 'setuptools==75.8.2' wheel 'pytest==8.3.5'
  build_dir="$(mktemp -d "$project_root/var/deps/build.XXXXXX")"
  git clone https://github.com/intrig-unicamp/mininet-wifi.git "$build_dir/mininet-wifi"
  git -C "$build_dir/mininet-wifi" checkout 90c2d1df56fe11aa49ef07cf86fd166e842e8761
  # The pinned upstream .gitmodules uses HTTP; retain certificate-verified HTTPS.
  git -C "$build_dir/mininet-wifi" config submodule.hostap.url https://w1.fi/hostap.git
  # Derive a local installer. Leave OS identity and the upstream tracked script intact.
  python3 - "$build_dir/mininet-wifi/util/install.sh" "$base_release" <<'PY'
from pathlib import Path
import sys
source = Path(sys.argv[1])
text = source.read_text()
marker = '# Kernel params'
if text.count(marker) != 1:
    raise SystemExit('Upstream installer changed; inspect before adapting it')
text = text.replace(marker, 'DIST="Ubuntu"\nRELEASE="'+sys.argv[2]+'"\n'+marker, 1)
# Upstream changes /usr/bin/python; our explicit PYTHON venv removes that need.
line = '            ln -sf python3 /usr/bin/python'
if line not in text:
    raise SystemExit('Expected upstream Python symlink instruction not found')
text = text.replace(line, '            : # explicit isolated PYTHON supplied by ACN-EL')
text = text.replace(' --break-system-packages', '')
source.with_name('install-mint.local.sh').write_text(text)
PY
  (
    cd "$build_dir/mininet-wifi"
    sudo env PYTHON="$project_root/.emulator-venv/bin/python" bash util/install-mint.local.sh -Wln
  ) 2>&1 | tee "$project_root/var/install-emulator.log"
  touch var/emulator-installed
fi
sudo .emulator-venv/bin/python -m simulation.preflight
echo 'Setup complete. Launch with: bash scripts/start-mint.sh'
