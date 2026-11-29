#!/bin/sh
set -eu
# Offline resource-only APK packaging test; not an app build or SDK parity.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
framework=$(dpkg-query -L android-framework-res | grep '/framework-res\.apk$' | head -n 1)
test -n "$framework"
test -r "$framework"
aapt version
adb version
apksigner version
java -version
cat > "$tmp/AndroidManifest.xml" <<'MANIFEST'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.gpubnb.openprobe">
  <uses-sdk android:minSdkVersion="21" />
  <application android:label="GPUbnb open tooling probe" android:hasCode="false"/>
</manifest>
MANIFEST
aapt package -f -M "$tmp/AndroidManifest.xml" -I "$framework" -F "$tmp/probe.apk"
test -s "$tmp/probe.apk"
aapt dump badging "$tmp/probe.apk" | grep "package: name='org.gpubnb.openprobe'"
printf '%s\n' 'Open tools resource APK probe passed; full Mobile qualification NOT established.'
