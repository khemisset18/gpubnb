#!/bin/sh
set -eu
# Offline resource APK and ADB host tools test.
tmp=$(mktemp -d)
export ADB_SERVER_SOCKET="localfilesystem:$tmp/adb.sock"
adb_started=false
cleanup() {
  if "$adb_started"; then
    adb kill-server >/dev/null 2>&1 || true
  fi
  rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
framework=$(dpkg-query -L android-framework-res | grep '/framework-res\.apk$' | head -n 1)
test -n "$framework"
test -r "$framework"
aapt version
adb version
apksigner version
java -version
adb start-server
adb_started=true
test -S "$tmp/adb.sock"
devices=$(adb devices)
printf '%s\n' "$devices" | grep -Fx 'List of devices attached'
adb kill-server
adb_started=false
cat > "$tmp/AndroidManifest.xml" <<'MANIFEST'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.gpubnb.openprobe">
  <uses-sdk android:minSdkVersion="21" />
  <application android:label="GPUbnb open tooling probe" android:hasCode="false"/>
</manifest>
MANIFEST
aapt package -f -M "$tmp/AndroidManifest.xml" -I "$framework" -F "$tmp/probe-unsigned.apk"
keytool -genkeypair -alias probe -keyalg RSA -keysize 2048 -validity 1 \
  -dname 'CN=GPUbnb disposable APK probe' -storetype PKCS12 \
  -keystore "$tmp/probe.p12" -storepass fixture-probe -keypass fixture-probe
apksigner sign --ks "$tmp/probe.p12" --ks-pass pass:fixture-probe \
  --out "$tmp/probe.apk" "$tmp/probe-unsigned.apk"
apksigner verify --verbose "$tmp/probe.apk"
aapt dump badging "$tmp/probe.apk" | grep "package: name='org.gpubnb.openprobe'"
printf '%s\n' 'Open tools verified the signed resource APK and the local ADB server.'
