#!/bin/bash
# 다시 만들기(중복·형식 오류 → 시드 바꿈 → 원래 모델)를 넣기 전에 잰 생성 평가를 다시 잰다(eval_generate.py RETRY_VERSION).
# GPU 를 학습과 나눠 쓸 수 없어(4080 16GB, 학습 중 15GB 사용) queue.sh 가 할 일이 없을 때만 돈다. tmux 세션 'reeval'.
# 기다리지 않도록 아직 시작하지 않은 설정은 configs/hold/ 로 옮겨 두었다가(queue.sh 는 configs/E*.json 만 본다) 끝나면 되돌린다.
source /venv/main/bin/activate
cd /workspace/finetuning || exit 1
mkdir -p configs/hold
for config in configs/E*.json; do
  id=$(basename "$config" .json)
  [ -d "experiments/$id" ] || mv "$config" configs/hold/
done
idle() {   # 모든 설정에 DONE·FAILED 가 있고 학습·평가 프로세스가 없다
  for config in configs/E*.json; do
    id=$(basename "$config" .json)
    [ -f "experiments/$id/DONE" ] || [ -f "experiments/$id/FAILED" ] || return 1
  done
  ! pgrep -f "scripts/(train|eval_generate).py" > /dev/null
}
until idle; do sleep 120; done
for done in experiments/E*/DONE; do
  dir=$(dirname "$done"); id=$(basename "$dir")
  grep -q '"retry_version"' "$dir/gen_metrics.json" 2>/dev/null && continue
  echo "REEVAL $id $(date -Is)" >> "$dir/run.log"
  python scripts/eval_generate.py "$id" >> "$dir/run.log" 2>&1 || echo "REEVAL FAILED $id" >> "$dir/run.log"
done
python scripts/plots.py && python scripts/analyze.py
mv configs/hold/E*.json configs/ 2>/dev/null
echo "REEVAL END $(date -Is)"
