#!/bin/bash
set -eu
cd "$(dirname "$0")"
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
if [ "${1:-}" = test ];then
 python3 tests/lesson.py
 exec python3 simulator/lab.py --test
fi
exec python3 simulator/lab.py
