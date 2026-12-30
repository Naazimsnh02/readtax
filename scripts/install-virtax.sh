#!/usr/bin/env bash
# One-server virtax on this host, as docs.virtax.dev/setup/install/one-server describes.
# It changes SSH, routing and firewall settings: use a throwaway machine.
set -euo pipefail
version=${VIRTAX_VERSION:-0.1.27}
base=https://storage.googleapis.com/virtax-releases
work=${VIRTAX_DIR:-$HOME/virtax-one}
mkdir -p "$work" && cd "$work"

uname -r; nproc; free -h; df -h /; ls -l /dev/kvm
read -r card addr < <(ip -4 route get 1.1.1.1 | sed -nE 's/.* dev ([^ ]+).* src ([^ ]+).*/\1 \2/p')

# The installer reaches the server over SSH, even when it is this one.
install -d -m 700 ~/.ssh
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys; chmod go-w ~
sudo systemctl start ssh
ssh-keyscan -H "$addr" >> ~/.ssh/known_hosts 2>/dev/null
ssh -o BatchMode=yes "$USER@$addr" sudo -n true

# Docker's firewall drops the machines' traffic otherwise.
sudo sysctl -qw net.ipv4.conf.all.rp_filter=2
sudo iptables -I FORWARD -s 10.64.0.0/10 -j ACCEPT
sudo iptables -I FORWARD -d 10.64.0.0/10 -j ACCEPT

for file in SHA256SUMS virtax-install-linux-x86_64; do
  curl -fsSLO --retry 3 "$base/releases/$version/$file"
done
grep ' virtax-install-linux-x86_64$' SHA256SUMS | sha256sum -c
chmod +x virtax-install-linux-x86_64
rm -f cluster.toml
./virtax-install-linux-x86_64 init --example single-node
sed -i -E -e "s/^version = .*/version = \"$version\"/" \
  -e "s/^ssh = .*/ssh = \"$USER@$addr\"/" -e "s/^outside = .*/outside = \"$card\"/" \
  -e "/^#/! s/192\.0\.2\.10/$addr/g" cluster.toml
./virtax-install-linux-x86_64 up cluster.toml
curl -fsSL "$base/install-vx.sh" | VIRTAX_VERSION=$version sh

key=$(cat .virtax-state/api-key)
if [ -n "${GITHUB_ENV:-}" ]; then
  echo "::add-mask::$key"
  printf 'VIRTAX_API=%s\nVIRTAX_API_KEY=%s\n' "$addr" "$key" >> "$GITHUB_ENV"
  echo "$HOME/.local/bin" >> "$GITHUB_PATH"
fi
VIRTAX_API=$addr VIRTAX_API_KEY=$key ~/.local/bin/vx node list
if [ -z "${GITHUB_ENV:-}" ]; then   # say how to sign in, not the key itself
  printf '\nTo use vx in this shell:\n  export PATH="$HOME/.local/bin:$PATH" VIRTAX_API=%s VIRTAX_API_KEY="$(cat %q)"\n' \
    "$addr" "$work/.virtax-state/api-key"
fi
