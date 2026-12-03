#!/bin/bash
D=$(cd "$(dirname "$0")" && pwd)
for p in kcm apiserver etcd; do [ -f $D/$p.pid ] && kill $(cat $D/$p.pid) 2>/dev/null; rm -f $D/$p.pid; done
sleep 1; echo down
