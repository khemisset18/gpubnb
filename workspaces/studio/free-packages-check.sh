#!/usr/bin/env bash
# Fails the build when a system package does not come from Ubuntu's free sections.
set -Eeuo pipefail
bad="$(dpkg-query -W -f '${Package} ${Section}\n' | grep -E ' (multiverse|restricted|non-free|non-free-firmware|contrib)(/|$)' || true)"
if [[ -n "$bad" ]]; then echo "non-free packages: $bad" >&2; exit 1; fi
codecs="$({ ffmpeg -hide_banner -encoders; ffmpeg -hide_banner -decoders; } 2>/dev/null | awk '$1 ~ /^[VAS][A-Z.]{5}$/ {print $2}')"
grep -qx libvpx-vp9 <<<"$codecs" || { echo "ffmpeg codec list unreadable" >&2; exit 1; }
if grep -iE '264|265|hevc|vvc|evc|aac|mpeg|ac3|dts|dca|vc1|wmv|wma|amr|mp3' <<<"$codecs"; then
  echo "codec that is not royalty-free enabled in ffmpeg" >&2; exit 1
fi
echo "packages: $(dpkg-query -W | wc -l), none from a non-free section"
