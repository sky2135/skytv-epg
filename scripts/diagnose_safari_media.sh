#!/usr/bin/env bash
# Short made-up films in the forms that the servers use, to see which of them Safari plays.
set -euo pipefail
cd "$1"
picture=(-f lavfi -i "testsrc2=size=640x360:rate=25") sound=(-f lavfi -i "sine=frequency=440:sample_rate=48000")
make() { ffmpeg -v error -y "${picture[@]}" "${sound[@]}" -t 12 "$@"; }
h264=(-c:v libx264 -preset ultrafast -g 50 -pix_fmt yuv420p) aac=(-c:a aac -ac 2)
hevc=(-c:v libx265 -preset ultrafast -x265-params log-level=none:keyint=50 -pix_fmt yuv420p) hevc10=(-c:v libx265 -preset ultrafast -x265-params log-level=none:keyint=50 -pix_fmt yuv420p10le)
make "${h264[@]}" "${aac[@]}" -movflags +faststart h264-aac.mp4 &
make "${h264[@]}" "${aac[@]}" h264-aac-index-at-end.mp4 &
make "${h264[@]}" -c:a ac3 -ac 2 -movflags +faststart h264-ac3.mp4 &
make "${h264[@]}" -c:a eac3 -ac 2 -movflags +faststart h264-eac3.mp4 &
make "${h264[@]}" "${aac[@]}" h264-aac.mkv &
make "${h264[@]}" -c:a eac3 -ac 2 h264-eac3.mkv &
make "${hevc10[@]}" "${aac[@]}" hevc10-aac.mkv &
make "${hevc[@]}" "${aac[@]}" -tag:v hev1 -movflags +faststart hevc-hev1.mp4 &
make "${hevc[@]}" "${aac[@]}" -tag:v hvc1 -movflags +faststart hevc-hvc1.mp4 &
make "${hevc10[@]}" "${aac[@]}" -tag:v hev1 -movflags +faststart hevc10-hev1.mp4 &
make "${hevc10[@]}" "${aac[@]}" -tag:v hvc1 -movflags +faststart hevc10-hvc1.mp4 &
make "${h264[@]}" "${aac[@]}" -f mpegts h264-aac.ts &
make "${h264[@]}" -c:a mp2 -ac 2 -f mpegts h264-mp2.ts &
make "${h264[@]}" -c:a ac3 -ac 2 -f mpegts h264-ac3.ts &
make "${hevc[@]}" "${aac[@]}" -f mpegts hevc-aac.ts &
wait
for name in h264-aac h264-mp2 h264-ac3 hevc-aac; do
  ffmpeg -v error -y -i "$name.ts" -c copy -hls_time 4 -hls_list_size 0 -hls_segment_filename "$name-%d.ts" "$name.m3u8"
done
ls -la
