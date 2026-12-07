#!/bin/bash
# sync.sh - 이 PC 와 GPU 서버 사이 finetuning 폴더 복사(finetuning/README §5).
# 이 PC ↔ GPU 서버 finetuning 폴더 동기화(Git Bash). 두 곳의 폴더 구조는 같다.
#   push : 이 PC → 서버  (scripts, configs, data, README.md)
#   pull : 서버 → 이 PC  (experiments 결과·어댑터·그래프, plots, RESULTS.md, ANALYSIS.md). 체크포인트는 받지 않는다.
#          이미 DONE 까지 받은 실험은 다시 받지 않는다(어댑터가 실험당 약 130MB).
#          주의: 그래서 서버에서 reeval.sh 로 다시 잰 실험의 gen_metrics.json 은 pull 로 다시 받아지지 않는다.
# 방식: 한쪽에서 tar 로 묶어 표준 출력으로 내보내고, ssh 파이프 건너편에서 tar 로 푼다(rsync 를 쓰지 않는다).
#   push 는 서버 쪽 같은 이름의 파일을 덮어쓰고, 지운 파일을 서버에서 지우지는 않는다.
#   reeval.sh 가 도는 동안 push 하면 configs/hold/ 로 옮겨 둔 설정이 configs/ 에 되살아나므로 하지 않는다(README §5).
# 서버 주소는 FT_HOST·FT_PORT 로 바꾼다. 인스턴스를 새로 빌리면 이 둘만 바꾸면 된다.
HOST=${FT_HOST:-root@172.218.118.138}
PORT=${FT_PORT:-55476}
REMOTE=/workspace/finetuning
cd "$(dirname "$0")/.." || exit 1
# BatchMode=yes: 암호를 묻지 않고 키 인증만 쓴다(실패하면 바로 끝난다). ConnectTimeout: 꺼진 인스턴스에서 오래 멈추지 않게 20초
SSH="ssh -o BatchMode=yes -o ConnectTimeout=20 -p $PORT $HOST"
case "$1" in
  push)
    tar cf - scripts configs data README.md | $SSH "mkdir -p $REMOTE && tar xf - -C $REMOTE" ;;
  pull)
    # 이 PC 에 DONE 이 있는 실험 폴더마다 --exclude 를 붙여 서버 tar 에서 뺀다
    skip=""
    for done in experiments/E*/DONE; do
      [ -f "$done" ] && skip="$skip --exclude=experiments/$(basename "$(dirname "$done")")"
    done
    $SSH "cd $REMOTE && tar cf - --exclude=checkpoints $skip experiments plots RESULTS.md ANALYSIS.md 2>/dev/null" | tar xf - ;;
  *) echo "usage: sync.sh push|pull"; exit 2 ;;
esac
