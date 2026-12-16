#!/bin/bash
# Post mentor-ezhu to Instagram once the YouTube scheduling job in the container has finished (one Chrome, one Claude at a time).
while pgrep -f "yt_sched.md" >/dev/null; do sleep 30; done
sleep 20
bash /root/temp/movie-maker/channel/jobs/instagram/post_ig.sh mentor-ezhu > /root/temp/movie-maker/data/channel/instagram/post_mentor-ezhu.log 2>&1
