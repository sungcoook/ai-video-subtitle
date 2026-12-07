#!/bin/bash
# reeval.sh - 끝난 실험의 생성 평가만 새 평가 규칙으로 다시 잰다(finetuning/README §5 '다시 재기'). 학습은 다시 하지 않는다.
# 다시 만들기(중복·형식 오류 → 시드 바꿈 → 원래 모델)를 넣기 전에 잰 생성 평가를 다시 잰다(eval_generate.py RETRY_VERSION).
# 대상: gen_metrics.json 에 "retry_version" 이 없는 DONE 실험. eval_generate.py 가 새로 쓴 gen_metrics.json 에는 이 키가 있어
#   한 번 다시 잰 실험은 다시 돌려도 건너뛴다. RETRY_VERSION 값 자체는 비교하지 않는다(키가 있는지만 본다).
# GPU 를 학습과 나눠 쓸 수 없어(4080 16GB, 학습 중 15GB 사용) queue.sh 가 할 일이 없을 때만 돈다. tmux 세션 'reeval'.
# 기다리지 않도록 아직 시작하지 않은 설정은 configs/hold/ 로 옮겨 두었다가(queue.sh 는 configs/E*.json 만 본다) 끝나면 되돌린다.
# queue.sh 와 같은 서버 가상환경과 작업 폴더
source /venv/main/bin/activate
cd /workspace/finetuning || exit 1
mkdir -p configs/hold
# experiments/<id> 폴더가 아직 없는 설정(= 큐가 시작하지 않은 실험)만 hold 로 옮긴다. 지금 도는 실험은 그대로 끝나게 둔다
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
# 큐가 지금 실험을 끝낼 때까지 2분마다 확인한다
until idle; do sleep 120; done
# DONE 인 실험마다 생성 평가만 다시 잰다. 실패해도 FAILED 를 만들지 않고 run.log 에 적은 뒤 다음 실험으로 간다
for done in experiments/E*/DONE; do
  dir=$(dirname "$done"); id=$(basename "$dir")
  grep -q '"retry_version"' "$dir/gen_metrics.json" 2>/dev/null && continue
  echo "REEVAL $id $(date -Is)" >> "$dir/run.log"
  python scripts/eval_generate.py "$id" >> "$dir/run.log" 2>&1 || echo "REEVAL FAILED $id" >> "$dir/run.log"
done
# 바뀐 gen_metrics.json 으로 결과표·그래프와 통계 비교를 다시 만든 뒤, 옮겨 둔 설정을 되돌려 큐가 이어 가게 한다
python scripts/plots.py && python scripts/analyze.py
mv configs/hold/E*.json configs/ 2>/dev/null
echo "REEVAL END $(date -Is)"
