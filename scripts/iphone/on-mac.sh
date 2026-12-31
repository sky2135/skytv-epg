#!/bin/bash
# A made-up page on a simulated iPhone of a GitHub Mac, used with real touches. Prints what it saw, and the pictures as text.
set -u
cd "$(dirname "$0")"
work=/tmp/walk; mkdir -p $work/hand $work/out $work/certs
began=$(date +%s); say() { echo "[$(($(date +%s) - began)) s] $*"; }
sudo ifconfig lo0 alias 127.0.0.2 up
printf '127.0.0.2 page.test\n127.0.0.1 data.test\n127.0.0.1 guide.test\n' | sudo tee -a /etc/hosts >/dev/null
bash cert.sh $work/certs guide.test
device="$(xcrun simctl list devices available -j | python3 -c "
import json, sys
for runtime, devices in sorted(json.load(sys.stdin)['devices'].items(), reverse=True):
    for d in devices:
        if 'iOS' in runtime and d['name'].startswith('iPhone 1'): print(d['udid'], runtime.rsplit('.', 1)[-1], d['name']); sys.exit()")"
id="${device%% *}"; say "device ${device#* }, node $(node --version)"
xcrun simctl boot "$id" &
( for chance in 1 2 3; do command -v xcodegen >/dev/null && break; HOMEBREW_NO_AUTO_UPDATE=1 brew install -q xcodegen >/tmp/brew.txt 2>&1 || sleep 8; done
  xcodegen generate -q && xcodebuild build-for-testing -project Hand.xcodeproj -scheme Hand -destination "platform=iOS Simulator,id=$id" -derivedDataPath $work/derived \
    CODE_SIGN_IDENTITY=- COMPILER_INDEX_STORE_ENABLE=NO >$work/build.log 2>&1; echo "built: $?" ) &
building=$!
sudo node doors.mjs 127.0.0.2:80=8080 127.0.0.1:80=8080 127.0.0.1:443=8443 >$work/doors.txt 2>&1 &
xcrun simctl bootstatus "$id" >/dev/null; say "started"
xcrun simctl keychain "$id" add-root-cert $work/certs/cert.pem && say "certificate in"
wait $building; say "hand built"; grep -E "error:" $work/build.log | head
TEST_RUNNER_HAND=$work/hand xcodebuild test-without-building -project Hand.xcodeproj -scheme Hand -destination "platform=iOS Simulator,id=$id" -derivedDataPath $work/derived \
  >$work/hand.log 2>&1 &
KEY=$work/certs/key.pem CERT=$work/certs/cert.pem node --experimental-transform-types --no-warnings mechanics.ts mac "$id" $work/hand $work/out "$PWD/film.mp4"
say "walked"; sleep 3
grep -E "error:|Executed|failed" $work/hand.log | head -20
cat $work/doors.txt
cd $work/out || exit 0
for picture in *.png; do
  sips -Z 700 -s format jpeg -s formatOptions 45 "$picture" --out /tmp/small.jpg >/dev/null
  echo "picture $picture $(base64 -i /tmp/small.jpg | tr -d '\n')"
done
for dump in *.txt; do
  echo "dump $dump $(wc -l <"$dump")"; grep -oE "(Button|Cell|StaticText|Icon|Alert|Sheet|TextField|SecureTextField|Image|WebView|Link|Key|Application|Window)[^a-z].*" "$dump" | sed -E 's/, 0x[0-9a-f]+//; s/^/  /' | cut -c1-170 | head -60
done
tar czf - -C "$OLDPWD" Hand.xcodeproj | base64 | tr -d '\n' | sed 's/^/project /'; echo
say "end"
