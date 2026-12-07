#!/bin/bash
# queue.sh - GPU 서버의 실험 큐(finetuning/README §5).
# GPU 서버 실험 큐. configs/E*.json 을 번호 순서로 보고, 결과(DONE·FAILED)가 없는 실험을 하나씩 돌린다.
# 돌리는 중에 configs/ 에 새 설정을 올리면 다음 차례에 잡힌다. tmux 세션 'queue' 에서 끝없이 돈다.
# 실험 하나 = 학습(train.py) → 생성 평가(eval_generate.py) → DONE 표시 → 그래프·결과표(plots.py) → 통계 비교(analyze.py).
# 판정: train.py 와 eval_generate.py 가 모두 0 으로 끝나야 DONE 이다. 둘 중 하나라도 실패하면 FAILED 를 남긴다.
#   plots.py·analyze.py 의 실패는 판정에 넣지 않는다(run.log 에만 남는다).
#   이 둘은 DONE 을 만든 뒤에 돈다. analyze.py 는 DONE 인 실험만 보기 때문이다(아래 touch 줄 주석).
#   FAILED 인 실험은 다시 돌리지 않는다. 다시 돌리려면 experiments/<id>/FAILED 를 지운다.
# 실행 위치: 서버(/workspace/finetuning). 이 PC 에서는 돌리지 않는다. 시작은 README §5 의 tmux 명령, 올리기는 sync.sh push.
# 함께 쓰는 파일: reeval.sh 가 configs/hold/ 로 설정을 잠시 옮겨 이 큐를 비운다(이 큐는 configs/E*.json 만 본다).
# 서버 이미지의 파이썬 가상환경(unsloth·trl·peft·transformers·torch·matplotlib 설치)을 켠다
source /venv/main/bin/activate
cd /workspace/finetuning || exit 1
while true; do
  next=""
  # 글롭은 이름 순으로 펼쳐지고 실험 번호가 세 자리라(E000…) 이름 순이 곧 번호 순이다. 결과가 없는 첫 설정을 고른다
  for config in configs/E*.json; do
    id=$(basename "$config" .json)
    if [ ! -f "experiments/$id/DONE" ] && [ ! -f "experiments/$id/FAILED" ]; then next=$config; break; fi
  done
  # 할 일이 없으면 1분 뒤 다시 본다(새 설정을 기다린다)
  if [ -z "$next" ]; then sleep 60; continue; fi
  id=$(basename "$next" .json)
  mkdir -p "experiments/$id"
  # 실험별 로그. 처음에 > 로 새로 쓰고, 이후 단계의 표준 출력·오류는 모두 >> 로 덧붙인다
  log="experiments/$id/run.log"
  echo "START $id $(date -Is)" > "$log"
  if python scripts/train.py "$next" >> "$log" 2>&1 && python scripts/eval_generate.py "$id" >> "$log" 2>&1; then
    touch "experiments/$id/DONE"   # analyze.py 는 DONE 인 실험만 본다
    python scripts/plots.py >> "$log" 2>&1
    python scripts/analyze.py >> "$log" 2>&1
    echo "END $id $(date -Is)" >> "$log"
  else
    echo "FAILED $id $(date -Is)" >> "$log"
    touch "experiments/$id/FAILED"
  fi
done
