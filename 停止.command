#!/bin/bash
cd "$(dirname "$0")"
for f in .server.pid .demo.pid; do [ -f $f ] && kill "$(cat $f)" 2>/dev/null && echo "stopped $(cat $f)"; rm -f $f; done
echo "webmodel 已停止"
