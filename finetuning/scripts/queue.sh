#!/bin/bash
# GPU 서버 실험 큐. configs/E*.json 을 번호 순서로 보고, 결과(DONE·FAILED)가 없는 실험을 하나씩 돌린다.
# 돌리는 중에 configs/ 에 새 설정을 올리면 다음 차례에 잡힌다. tmux 세션 'queue' 에서 끝없이 돈다.
# 실험 하나 = 학습(train.py) → 생성 평가(eval_generate.py) → 그래프·결과표(plots.py) → DONE 표시.
source /venv/main/bin/activate
cd /workspace/finetuning || exit 1
while true; do
  next=""
  for config in configs/E*.json; do
    id=$(basename "$config" .json)
    if [ ! -f "experiments/$id/DONE" ] && [ ! -f "experiments/$id/FAILED" ]; then next=$config; break; fi
  done
  if [ -z "$next" ]; then sleep 60; continue; fi
  id=$(basename "$next" .json)
  mkdir -p "experiments/$id"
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
