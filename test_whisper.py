
from pathlib import Path
from faster_whisper import WhisperModel
from tqdm import tqdm
import time

# =====================================
# 1. 동영상 경로
# =====================================
video_path = Path(r"C:\Users\40053511\subtitle-ai-project\test_video.mp4")

# =====================================
# 2. Whisper 모델 설정
# =====================================
model_size = "turbo"  # small, medium, large-v3, turbo

if not video_path.is_file():
    raise FileNotFoundError(f"파일을 찾을 수 없습니다: {video_path}")

print("Whisper 모델 로딩 중...")
start_time = time.time()

model = WhisperModel(
    model_size,
    device="cpu",
    compute_type="int8",
    local_files_only=True
)

print("모델 로딩 완료!")

# =====================================
# 3. 음성 인식
# =====================================
print("음성 인식 준비 중...")

segments, info = model.transcribe(
    str(video_path),
    language="ko",
    beam_size=5,
    vad_filter=True
)

duration = info.duration

print(f"동영상 길이: {duration:.2f}초")
print("음성 인식 시작!\n")

# =====================================
# 4. SRT 시간 변환 함수
# =====================================
def format_time(seconds):
    milliseconds = round(seconds * 1000)
    h, remainder = divmod(milliseconds, 3600000)
    m, remainder = divmod(remainder, 60000)
    s, ms = divmod(remainder, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

# =====================================
# 5. TXT + SRT 저장 및 진행률 표시
# =====================================
output_dir = Path.cwd() / "result"

# result 폴더가 없으면 자동 생성
output_dir.mkdir(parents=True, exist_ok=True)

txt_path = output_dir / f"result_{model_size}.txt"
srt_path = output_dir / f"result_{model_size}.srt"

count = 0
last_progress = 0.0

with tqdm(
    total=duration,
    desc="Whisper 음성 인식",
    unit="s",
    dynamic_ncols=True
) as pbar:

    with open(txt_path, "w", encoding="utf-8-sig") as txt_file, \
         open(srt_path, "w", encoding="utf-8") as srt_file:

        for segment in segments:
            text = segment.text.strip()

            # 진행률 갱신
            current = min(max(segment.end, last_progress), duration)
            pbar.update(current - last_progress)
            last_progress = current

            if not text:
                continue

            count += 1

            # 터미널에 자막 출력
            tqdm.write(
                f"[{segment.start:.2f}s ~ {segment.end:.2f}s] {text}"
            )

            # TXT 저장
            txt_file.write(text + "\n")

            # SRT 저장
            srt_file.write(
                f"{count}\n"
                f"{format_time(segment.start)} --> "
                f"{format_time(segment.end)}\n"
                f"{text}\n\n"
            )

    # 정상 완료 시 진행률 100%
    pbar.update(max(0, duration - last_progress))

# =====================================
# 6. 완료
# =====================================
elapsed = time.time() - start_time

print("\n========== 작업 완료 ==========")
print(f"모델: {model_size}")
print(f"자막 개수: {count}")
print(f"처리 시간: {elapsed:.2f}초")
print(f"TXT 저장: {txt_path}")
print(f"SRT 저장: {srt_path}")
