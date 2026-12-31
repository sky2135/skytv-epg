#!/bin/bash
# On a Mac of GitHub: starts a simulated iPhone and its hand, then one of the two walks.
#   on-mac.sh walk                     the page in ../../dist-phone with a made-up world and films/. The pictures go into the log
#                                      as text: a line "picture <name> <jpeg in base64>" each.
#   on-mac.sh real server_1 server_2   the page online at PAGE with real servers (SERVER_1_USERNAME, SERVER_1_PASSWORD ...). The log
#                                      gets lines without names, and all that was seen sealed for the key seal.pem.
set -u
cd "$(dirname "$0")" || exit 1
what=$1; shift
work=/tmp/walk; mkdir -p $work/hand $work/certs $work/out
began=$(date +%s); say() { echo "[$(($(date +%s) - began)) s] $*"; }
# The page's address leads to this Mac, where nothing listens for https. In the made-up world the rest of its internet does too.
sudo ifconfig lo0 alias 127.0.0.2 up
doors=(127.0.0.2:80=8080)
if [ "$what" = walk ]; then
  doors+=(127.0.0.1:80=8080 127.0.0.1:443=8443)
  printf '127.0.0.2 phone.test\n127.0.0.1 provider.test\n127.0.0.1 sky2135.github.io\n127.0.0.1 image.tmdb.org\n' | sudo tee -a /etc/hosts >/dev/null
  bash cert.sh $work/certs sky2135.github.io image.tmdb.org
  export KEY=$work/certs/key.pem CERT=$work/certs/cert.pem TRUSTED=$work/trusted
fi
device="$(xcrun simctl list devices available -j | python3 -c "
import json, sys
for runtime, devices in sorted(json.load(sys.stdin)['devices'].items(), reverse=True):
    for d in devices:
        if 'iOS' in runtime and d['name'].startswith('iPhone 1'): print(d['udid'], runtime.rsplit('.', 1)[-1], d['name']); sys.exit()")"
id="${device%% *}"; say "device ${device#* }, node $(node --version)"
sudo node doors.mjs "${doors[@]}" >$work/doors.txt 2>&1 &
( xcrun simctl boot "$id"; xcrun simctl bootstatus "$id" >/dev/null; say "the phone is on"
  # The keyboard's own introduction would lie over it.
  xcrun simctl spawn "$id" defaults write com.apple.keyboard.preferences DidShowContinuousPathIntroduction -bool true
  # This takes minutes, so the walk begins without it.
  [ "$what" = walk ] && xcrun simctl keychain "$id" add-root-cert $work/certs/cert.pem && touch $work/trusted && say "it trusts the certificate" ) &
xcodebuild build-for-testing -project Hand.xcodeproj -scheme Hand -destination "generic/platform=iOS Simulator" -derivedDataPath $work/derived \
  CODE_SIGN_IDENTITY=- COMPILER_INDEX_STORE_ENABLE=NO >$work/build.log 2>&1 || { grep "error:" $work/build.log | head; exit 1; }
say "the hand is built"
# Apple's tools end a test when an app leaves at the wrong moment. Then the hand is started again and goes on.
( for turn in 1 2 3 4 5 6; do
    TEST_RUNNER_HAND=$work/hand xcodebuild test-without-building -project Hand.xcodeproj -scheme Hand -destination "platform=iOS Simulator,id=$id" \
      -derivedDataPath $work/derived >$work/hand-$turn.log 2>&1 && break
    say "the hand fell: $(grep -m1 "error:" $work/hand-$turn.log | cut -c1-300)"
  done ) &
if [ "$what" = walk ]; then
  node --experimental-transform-types --no-warnings walk.ts mac "$id" $work/hand $work/out "$PWD/films"
else
  node --experimental-transform-types --no-warnings real.ts mac "$id" $work/hand $work/out "$@"
fi
say "the walk is over"
cd $work/out || exit 1
for picture in *.png; do
  sips -Z 1000 -s format jpeg -s formatOptions 50 "$picture" --out "${picture%.png}.jpg" >/dev/null && rm "$picture"
  [ "$what" = walk ] && echo "picture $picture $(base64 -i "${picture%.png}.jpg" | tr -d '\n')"
done
[ "$what" = walk ] || node "$OLDPWD/seal.mjs" "$OLDPWD/seal.pem" $work/out
say "end"
