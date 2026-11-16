#!/bin/bash
# 이 PC ↔ GPU 서버 finetuning 폴더 동기화(Git Bash). 두 곳의 폴더 구조는 같다.
#   push : 이 PC → 서버  (scripts, configs, data, README.md)
#   pull : 서버 → 이 PC  (experiments 결과·어댑터·그래프, plots, RESULTS.md). 체크포인트는 받지 않는다.
#          이미 DONE 까지 받은 실험은 다시 받지 않는다(어댑터가 실험당 약 130MB).
# 서버 주소는 FT_HOST·FT_PORT 로 바꾼다. 인스턴스를 새로 빌리면 이 둘만 바꾸면 된다.
HOST=${FT_HOST:-root@172.218.118.138}
PORT=${FT_PORT:-55476}
REMOTE=/workspace/finetuning
cd "$(dirname "$0")/.." || exit 1
SSH="ssh -o BatchMode=yes -o ConnectTimeout=20 -p $PORT $HOST"
case "$1" in
  push)
    tar cf - scripts configs data README.md | $SSH "mkdir -p $REMOTE && tar xf - -C $REMOTE" ;;
  pull)
    skip=""
    for done in experiments/E*/DONE; do
      [ -f "$done" ] && skip="$skip --exclude=experiments/$(basename "$(dirname "$done")")"
    done
    $SSH "cd $REMOTE && tar cf - --exclude=checkpoints $skip experiments plots RESULTS.md ANALYSIS.md 2>/dev/null" | tar xf - ;;
  *) echo "usage: sync.sh push|pull"; exit 2 ;;
esac
