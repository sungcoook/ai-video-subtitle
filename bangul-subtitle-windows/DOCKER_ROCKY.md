# 방울자막 도커 이식 안내 (Windows에서 만들고 Rocky Linux에서 실행)

이 문서는 방울자막을 **도커 이미지로 만들어 Rocky Linux 서버(폐쇄망)로 옮기는 방법**을 처음부터 끝까지 설명합니다.
명령어는 모두 복사해서 붙여 넣을 수 있게 적었습니다. 순서대로 따라 하면 됩니다.

> **검증 상태 (2026-12-10 기준, 자세한 내용은 맨 아래 "검증 상태와 한계")**
> - ✅ Windows 노트북의 Docker Desktop에서 이미지 빌드와 실행, 자막·목차·요약·문제 생성까지 확인(2026-12-07, 당시 모델 구성 OpenAI Whisper).
> - ✅ Cohere Transcribe용 새 패키지(torchaudio·kernels·transformers 5.27.0)를 넣은 이미지 빌드 성공(2026-12-10).
> - ⬜ 새 모델 구성(Cohere Transcribe)으로 컨테이너 안에서 자막 만들기: 아직 확인 기록 없음.
> - ✅ VirtualBox Rocky 가상머신(podman 6.1.4)에서 이미지 불러오기, nginx(HTTPS)·임시 인증서·비밀번호·SELinux 허용을 거쳐 `https://localhost`로 앱 화면 열림(2026-12-10).
> - ⬜ 가상머신에서 영상 처리(자막~문제), 폐쇄망 상태, 실제 서버, 서버 재부팅 뒤 자동 시작: **아직 시험하지 않음.**

---

## 0. 한눈에 보기

### 0.1 무엇을 전달하나: 파일 2개

| 파일 | 내용 | 도커 이미지인가 | 크기(대략) | 언제 보내나 |
|---|---|---|---|---|
| `bangul-app.tar` | 앱 코드 + Python 3.12 + 패키지(torch 등) + 요약 엔진(llama-server) + FFmpeg | ✅ 예 (`docker save`로 만든 파일) | 약 1.2~1.5GB | 코드가 바뀔 때마다 |
| `bangul-models.tar` | 모델 가중치 폴더(`cohere`, `turbo`, `text-analysis`, `harrier`) | ❌ 아니오 (그냥 폴더를 묶은 파일) | 약 8.8GB | 처음 한 번, 모델이 바뀔 때만 |

모델 가중치는 매우 커서 **이미지에 넣지 않습니다.** 서버의 폴더(예: `/srv/bangul/models`)에 한 번만 풀어 두고,
컨테이너를 실행할 때 **읽기 전용으로 연결**합니다. 이렇게 하면 코드만 고쳤을 때 1GB 남짓만 다시 보내면 됩니다.

### 0.2 서버에서의 모습

```
[서버 디스크] /srv/bangul/models   ← 모델 가중치 (bangul-models.tar 를 푼 것)
                    │  -v /srv/bangul/models:/app/models:ro,z  (읽기 전용 연결)
                    ▼
[컨테이너]   bangul-app            ← 방울자막 앱 (bangul-app.tar 를 불러온 것)
                    │  -v bangul-data:/app/workspace  (영상·결과·DB 저장 공간)
                    ▼
[도커 볼륨]  bangul-data           ← 컨테이너를 지워도 남는 작업 데이터
```

### 0.3 앱은 모델을 어떻게 찾나 (코드에 경로를 적지 않습니다)

앱은 항상 **앱 폴더 안의 `models` 폴더**(컨테이너 안에서는 `/app/models`)에서 모델을 찾습니다.

| 모델 | 앱이 찾는 위치 |
|---|---|
| 음성 인식 Cohere Transcribe (기본) | `/app/models/cohere/` |
| 음성 인식 OpenAI Whisper | `/app/models/turbo/` |
| 문장 경계(임베딩) Harrier | `/app/models/harrier/` |
| 목차·제목·요약·문제 생성 Qwen | `/app/models/text-analysis/` |

그래서 **서버의 실제 위치는 어디든 상관없습니다.** `docker run`의 `-v <서버 경로>:/app/models:ro,z`에서 앞부분만
그 경로로 적으면 됩니다. 지켜야 할 것은 **그 폴더 안의 구조**(위 표의 하위 폴더 이름) 하나뿐입니다.
이 저장소의 `bangul-subtitle-windows/models` 폴더가 이미 이 구조이므로 그대로 묶어서 보내면 됩니다.

---

## 1. 준비물

### 1.1 이미지를 만드는 Windows PC (인터넷 필요)

| 항목 | 내용 |
|---|---|
| Docker Desktop | <https://www.docker.com/products/docker-desktop> 에서 설치. 설치 화면에서 **Per-user installation + WSL 2** 선택 |
| 모델 폴더 | `C:\윈도우방울자막\bangul-subtitle-windows\models` 에 모델이 받아져 있어야 함(`방울자막 실행.bat`을 한 번 실행하면 받아짐) |
| 메모리 | 도커가 쓸 메모리를 12GB 이상으로 설정(아래 1.3). 기본 8GB면 요약 단계에서 실패함 |
| 디스크 | 여유 30GB 이상(이미지 약 4GB + 전달 파일 약 10GB + 여유) |

### 1.2 실행할 Rocky Linux (서버 또는 VirtualBox 가상머신)

| 항목 | 내용 |
|---|---|
| 컨테이너 프로그램 | `docker` 또는 `podman`. Rocky는 `podman-docker`를 설치하면 `docker` 명령을 그대로 쓸 수 있음 |
| 메모리(RAM) | **16GB 이상 권장.** Cohere Transcribe로 자막을 만드는 동안 약 14GB까지 씀(개발 PC 실측). 12GB면 OpenAI Whisper만 안정적 |
| 디스크 | 여유 25GB 이상(전달 파일 약 10GB + 풀린 모델 약 9GB + 이미지 약 3GB) + 작업할 영상·결과 공간 |
| CPU | x86_64(인텔·AMD 64비트) |

### 1.3 Windows의 도커 메모리를 12GB로 늘리기 (처음 한 번만)

Docker Desktop은 기본적으로 PC 메모리의 절반만 씁니다(16GB PC면 8GB). 방울자막은 요약 단계에서 앱 약 5GB와 요약 엔진 약 3GB를
함께 써서 8GB를 넘고, 넘으면 디스크(스왑)를 쓰며 아주 느려져 요약 요청이 15분 한도를 넘겨 실패합니다(2026-12-02 관측).

1. PowerShell을 열고 아래 명령으로 메모장을 엽니다. "새로 만들까요?"라고 물으면 **예**를 누릅니다.
   ```powershell
   notepad $env:USERPROFILE\.wslconfig
   ```
2. 아래 두 줄을 넣고 저장(Ctrl+S)합니다.
   ```
   [wsl2]
   memory=12GB
   ```
3. 파일 이름 뒤에 `.txt`가 붙지 않았는지 확인합니다. 아래 명령에 결과가 나오면 정상입니다.
   ```powershell
   Get-Item $env:USERPROFILE\.wslconfig
   ```
4. 트레이(화면 오른쪽 아래)의 고래 아이콘을 우클릭해 **Quit Docker Desktop**을 누른 뒤, WSL을 다시 시작합니다.
   ```powershell
   wsl --shutdown
   ```
5. 시작 메뉴에서 **Docker Desktop**을 다시 켜고, 왼쪽 아래가 초록색 **Engine running**이 될 때까지 기다립니다.
6. 확인합니다. 약 `12000000000`(12GB)이 나오면 성공입니다.
   ```powershell
   docker info --format "{{.MemTotal}}"
   ```

---

## 2. Windows에서 이미지 만들고 확인하기

> 명령은 모두 **PowerShell**에 입력합니다(cmd 아님). 코드 블록 하나씩 복사해서 붙여 넣고 Enter를 누르세요.
> 도커 명령을 쓰기 전에 **Docker Desktop이 켜져 있어야** 합니다(왼쪽 아래 초록색 Engine running).

### 2.1 최신 코드 받기
```powershell
cd C:\윈도우방울자막
```
```powershell
git pull
```

### 2.2 이미지 만들기 (build)
```powershell
cd C:\윈도우방울자막\bangul-subtitle-windows
```
```powershell
docker build -t bangul-app .
```
- `-t bangul-app`은 만들 이미지의 이름, 끝의 `.`은 "지금 폴더의 `Dockerfile`을 쓰라"는 뜻입니다.
- **처음에는 30분~1시간** 걸립니다(요약 엔진 llama-server 컴파일, Python 패키지 설치). 두 번째부터는 바뀐 부분만 다시 만들어
  코드만 고쳤다면 1~2분이면 끝납니다(화면에 `CACHED`가 보이는 단계는 건너뛴 것).
- 끝나면 확인합니다. `CONTENT SIZE`가 전달할 크기(압축 기준)입니다.
  ```powershell
  docker images bangul-app
  ```

**이미지에 들어가는 것 / 빠지는 것** (`Dockerfile`, `.dockerignore`)
- 들어감: Rocky Linux 9 바탕, 전용 Python 3.12, `requirements-windows.txt`의 패키지(torch는 CPU 전용판), 소스에서 빌드한 llama-server b11789,
  FFmpeg와 한국어 글꼴, 앱 코드(`backend/`, `frontend/`, 실행기).
- 빠짐: `models`(모델 가중치), `workspace`(영상·결과), `.venv`·`tools`(Windows용 실행 파일), `.state`(로그), `tests` 등.

### 2.3 실행해 보기 (run)
```powershell
docker run --rm -p 8000:8000 -v "C:\윈도우방울자막\bangul-subtitle-windows\models:/app/models:ro" -v bangul-data:/app/workspace bangul-app
```
| 옵션 | 뜻 |
|---|---|
| `--rm` | 끄면(Ctrl+C) 컨테이너를 자동으로 지움. 작업 데이터는 `bangul-data` 볼륨에 남음 |
| `-p 8000:8000` | 이 PC의 8000번 포트를 컨테이너의 8000번에 연결 |
| `-v "...\models:/app/models:ro"` | 이 PC의 모델 폴더를 컨테이너 안 `/app/models`로 **읽기 전용** 연결 |
| `-v bangul-data:/app/workspace` | 영상·결과·DB를 도커 볼륨 `bangul-data`에 저장 |

화면에 `Uvicorn running on http://0.0.0.0:8000`이 나오면 준비된 것입니다. **이 PowerShell 창은 켜 둡니다.**

### 2.4 Chrome에서 확인
1. 주소창에 **`http://localhost:8000`** 을 입력합니다.
   - ⚠️ 로그에 보이는 `http://0.0.0.0:8000`은 접속 주소가 아닙니다. 그대로 열면 `ERR_ADDRESS_INVALID`가 납니다.
2. 짧은 영상(1~3분)을 올리고 생성 범위를 **문제 생성**까지 둡니다.
3. 모델을 **Whisper**로 한 번, **Transcribe**로 한 번 처리해 자막 → 목차 → 요약 → 문제가 모두 "완료"되는지 봅니다.
4. 끝나면 PowerShell 창에서 `Ctrl+C`를 눌러 끕니다.

---

## 3. 전달할 파일 2개 만들기 (Windows PowerShell)

### 3.1 담을 폴더 만들기
```powershell
mkdir C:\bangul-tar -Force
```

### 3.2 앱 이미지 → `bangul-app.tar`
```powershell
docker save -o C:\bangul-tar\bangul-app.tar bangul-app
```
도커 이미지를 파일 하나로 저장합니다. 모델은 들어가지 않습니다.

### 3.3 모델 폴더 → `bangul-models.tar`
```powershell
tar -cf C:\bangul-tar\bangul-models.tar --exclude=qwen3-aligner --exclude=.cache -C C:\윈도우방울자막\bangul-subtitle-windows models
```
- 도커와 상관없이 `models` 폴더를 그대로 묶습니다(Windows 기본 `tar` 사용). 8GB가 넘어 몇 분 걸립니다.
- 쓰지 않는 `qwen3-aligner`와 다운로드 캐시(`.cache`)는 뺍니다.

### 3.4 크기 확인
```powershell
Get-ChildItem C:\bangul-tar | Select-Object Name, @{n="GB";e={[math]::Round($_.Length/1GB,2)}}
```

### 3.5 (가상머신 시험용) 시험할 짧은 영상도 `C:\bangul-tar`에 복사해 둡니다
폐쇄망 상태로 시험하므로 영상도 미리 옮겨야 합니다.

---

## 4. 연습: VirtualBox의 Rocky 가상머신에서 시험하기

실제 서버에 가기 전에 이 PC의 VirtualBox 가상머신으로 똑같이 해 봅니다.

### 4.1 가상머신 메모리 늘리기
1. Rocky 가상머신을 **끈 상태**로 둡니다.
2. VirtualBox에서 Rocky를 선택 → **설정 → 시스템 → 마더보드 → 기본 메모리**를 **12288MB 이상**으로 바꾸고 확인.
   Cohere Transcribe까지 시험하려면 PC가 허락하는 만큼 더 올립니다.
3. 가상머신을 켜고 로그인합니다.
4. 디스크 여유를 확인합니다(`Avail` 칸, 25GB 이상).
   ```bash
   df -h ~ /srv /var/lib/containers
   ```

### 4.2 컨테이너 프로그램 설치 (인터넷이 될 때, 처음 한 번)
```bash
sudo dnf install -y podman-docker
```
```bash
docker --version
```
`Emulate Docker CLI using podman.` 안내와 버전이 나오면 준비된 것입니다(팟맨이 `docker` 명령을 대신 받음).

팟맨을 설치·업데이트한 직후 실행할 때 `netavark: ... invalid type` 오류가 나면, 함께 쓰는 부품 버전이 어긋난 것입니다. 맞춰 줍니다.
```bash
sudo dnf upgrade -y netavark aardvark-dns containers-common conmon crun
```

### 4.3 파일 옮기기 (Windows → 가상머신)
**① Windows PowerShell — 잠깐 파일 서버를 엽니다.** (이 창은 켜 둡니다. 9000번은 다른 프로그램이 쓰고 있을 수 있어 9100번을 씁니다)
```powershell
cd C:\bangul-tar; & "C:\윈도우방울자막\bangul-subtitle-windows\.venv\Scripts\python.exe" -m http.server 9100
```
방화벽 허용 창이 뜨면 **허용**을 누릅니다.

**② Rocky 터미널 — 내려받습니다.** `10.0.2.2`는 VirtualBox 가상머신에서 본 Windows PC 주소입니다.
```bash
mkdir -p ~/bangul && cd ~/bangul
curl -O http://10.0.2.2:9100/bangul-app.tar
curl -O http://10.0.2.2:9100/bangul-models.tar
curl -O http://10.0.2.2:9100/시험영상파일이름.mp4
ls -lh
```
크기가 Windows에서 본 것과 같으면 됩니다.

**③** 다 받으면 Windows PowerShell 창에서 `Ctrl+C`를 눌러 파일 서버를 끕니다.

### 4.4 설치
아래 5.3, 5.4와 같습니다(모델 폴더 풀기 → 이미지 불러오기).

### 4.5 인터넷 끊기 (폐쇄망과 같은 상태)
VirtualBox 창 위쪽 메뉴에서 **장치 → 네트워크 → "케이블 연결됨" 체크 해제**.

### 4.6 실행과 확인
```bash
sudo docker run --rm -p 8000:8000 \
  -v /srv/bangul/models:/app/models:ro,z \
  -v bangul-data:/app/workspace \
  bangul-app
```
Rocky의 Firefox에서 **`http://localhost:8000`** 을 열고 2.4처럼 확인합니다. 끄려면 터미널에서 `Ctrl+C`.

---

## 5. 실제 서버(폐쇄망 Rocky Linux)에 설치하기

### 5.1 반입
- `bangul-app.tar`, `bangul-models.tar`, 이 문서를 USB나 망연계(자료 반입) 시스템으로 서버에 옮깁니다.
- USB는 **exFAT 또는 NTFS**로 포맷된 것을 쓰세요. FAT32는 4GB가 넘는 파일을 담지 못합니다.
- 반입 시스템에 파일당 용량 제한이 있으면 보내기 전에 나누고, 서버에서 합칩니다.
  ```bash
  split -b 2G bangul-models.tar bangul-models.tar.part-      # 나누기 (리눅스·Git Bash)
  cat bangul-models.tar.part-* > bangul-models.tar             # 서버에서 합치기
  ```

### 5.2 서버에 docker 또는 podman이 있는지 확인
```bash
docker --version || podman --version
```
둘 다 없으면 폐쇄망에서는 `dnf install`이 안 되므로, 서버 관리자에게 설치를 요청하거나 같은 Rocky 버전의 설치 파일(RPM)을 따로 반입해야 합니다.
podman만 있으면 아래 명령의 `docker`를 `podman`으로 바꿔 써도 됩니다.

### 5.3 모델 폴더 풀기
```bash
sudo rm -rf /srv/bangul/models          # 예전 모델이 있으면 지우고 새로 (처음이면 아무 일도 안 함)
sudo mkdir -p /srv/bangul
sudo tar -xf bangul-models.tar -C /srv/bangul
ls /srv/bangul/models
```
`cohere  harrier  MODEL_MANIFEST.json  text-analysis  turbo`가 보이면 됩니다.
`/srv/bangul` 대신 다른 디스크(예: NAS 경로)를 써도 됩니다. 그때는 아래 실행 명령의 `-v` 앞부분을 그 경로로 바꿉니다.

### 5.4 앱 이미지 불러오기
```bash
sudo docker load -i bangul-app.tar
sudo docker images
```
목록에 `bangul-app`이 보이면 됩니다. 다 됐으면 tar 파일 두 개는 지워도 됩니다.

> **`sudo`를 붙이는 이유:** 일반 사용자로 podman을 쓰면 `/var/lib/containers/storage/libpod: permission denied`가 날 수 있습니다.
> `sudo`로 불러온 이미지는 `sudo`로 실행해야 보입니다(관리자와 일반 사용자의 이미지 보관함이 따로 있음). 항상 `sudo`를 붙이세요.

### 5.5 먼저 간단히 실행해 확인 (시험 모드)
```bash
sudo docker run --rm -p 8000:8000 \
  -v /srv/bangul/models:/app/models:ro,z \
  -v bangul-data:/app/workspace \
  bangul-app
```
- `:ro`는 읽기 전용, `z`는 Rocky의 보안 기능 **SELinux** 때문에 필요합니다. `z`가 없으면 컨테이너가 모델 폴더를 읽지 못합니다.
- 서버 안의 브라우저에서 `http://localhost:8000` 으로 확인한 뒤 `Ctrl+C`로 끕니다.

### 5.6 운영 모드로 실행: nginx(HTTPS) 뒤에 두기

사용자에게는 `https://bangul.회사도메인`처럼 **도메인과 HTTPS**로 열어 줍니다. 구조는 [ENGINEERING 3.1](../docs/ENGINEERING.md)의
"역방향 프록시(nginx) 뒤에 두기"와 같습니다.

```
사용자 PC의 Chrome ──https──▶ [서버] nginx (443, 인증서, 비밀번호) ──▶ [서버] 방울자막 컨테이너 (127.0.0.1:8000)
```

**미리 받아 둘 것 (전산팀·서버 관리자)**
| 항목 | 설명 |
|---|---|
| 도메인 이름 | 사내 DNS에 `bangul.회사도메인 → 서버 IP` 등록 |
| HTTPS 인증서 | 그 도메인용 사내 인증서(`.crt`)와 키(`.key`). 직접 만든 인증서는 Chrome에 경고가 뜸 |
| nginx | 서버에 설치(`sudo dnf install -y nginx`, 폐쇄망이면 RPM 반입) |
| 방화벽 | 443(HTTPS), 필요하면 80(→443 이동) 열기 |

**① 앱 컨테이너를 서버 안에서만 열리게 띄우기** (백그라운드 실행)
```bash
sudo docker run -d --name bangul --restart=always --network host \
  -e BANGUL_BIND=127.0.0.1 \
  -e SUBTITLE_ALLOWED_HOSTS=localhost,127.0.0.1,[::1],bangul.회사도메인 \
  -v /srv/bangul/models:/app/models:ro,z \
  -v bangul-data:/app/workspace \
  bangul-app
```
| 옵션 | 뜻 |
|---|---|
| `-d` | 백그라운드 실행(터미널을 닫아도 계속 켜짐) |
| `--name bangul` | 컨테이너 이름. 끄기·로그 보기에 씀 |
| `--restart=always` | 꺼지면 다시 켬 |
| `--network host` + `BANGUL_BIND=127.0.0.1` | 앱을 서버 안(127.0.0.1:8000)에만 열어 바깥에서 직접 못 들어오게 함. 앞의 nginx만 접속 |
| `SUBTITLE_ALLOWED_HOSTS` | 사용자가 접속할 도메인. 빠뜨리면 `400 Invalid host` 오류 |

podman은 서버를 재부팅하면 `--restart=always` 컨테이너를 다시 켜 주는 서비스를 따로 켜야 합니다(docker는 필요 없음).
```bash
sudo systemctl enable --now podman-restart.service
```

**② HTTPS 인증서 두기**
```bash
sudo mkdir -p /etc/nginx/ssl
sudo cp bangul.crt bangul.key /etc/nginx/ssl/
sudo chmod 600 /etc/nginx/ssl/bangul.key
```
사내 인증서가 아직 없을 때 시험용으로 임시 인증서를 만드는 방법(브라우저에 "안전하지 않음" 경고가 뜸):
```bash
sudo openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
  -subj "/CN=bangul.회사도메인" \
  -keyout /etc/nginx/ssl/bangul.key -out /etc/nginx/ssl/bangul.crt
```

**③ 임시 비밀번호 만들기** (로그인 기능이 생기기 전까지 사이트 전체를 잠금)
```bash
echo "bangul:$(openssl passwd -apr1)" | sudo tee /etc/nginx/bangul.htpasswd
```
비밀번호를 두 번 묻습니다. 사용자 이름은 `bangul`입니다.

**④ nginx 설정 파일 만들기** — `/etc/nginx/conf.d/bangul.conf`
```bash
sudo vi /etc/nginx/conf.d/bangul.conf
```
아래 내용을 넣습니다(`bangul.회사도메인`은 실제 도메인으로 바꿈).
```nginx
server {
    listen 80;
    listen [::]:80;                # Rocky 는 localhost 를 IPv6(::1)로 먼저 연결한다
    server_name bangul.회사도메인;
    return 301 https://$host$request_uri;          # http 로 오면 https 로 보냄
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name bangul.회사도메인;

    ssl_certificate     /etc/nginx/ssl/bangul.crt;
    ssl_certificate_key /etc/nginx/ssl/bangul.key;

    auth_basic           "Bangul Studio";
    auth_basic_user_file /etc/nginx/bangul.htpasswd;

    client_max_body_size    8192m;    # 영상 업로드 한도(앱 기본 8192MB). 없으면 1MB 넘는 업로드가 모두 413
    proxy_request_buffering off;      # 큰 업로드를 nginx 가 디스크에 모았다 보내지 않게
    proxy_buffering         off;      # 진행 상황 실시간 표시(SSE)가 바로 도착하게
    proxy_read_timeout      3600s;    # 긴 다운로드·렌더
    proxy_send_timeout      3600s;

    location = /api/server/shutdown { return 403; }   # 화면의 '서버 종료'를 바깥에서 못 누르게

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host              $http_host;    # 포트까지 넘김(같은 출처 검사)
        proxy_set_header X-Forwarded-For   $remote_addr;  # 접속자 IP. $proxy_add_x_forwarded_for 를 쓰지 않음
        proxy_set_header X-Forwarded-Proto $scheme;       # https 였다는 표시
    }
}
```
각 줄을 넣는 이유는 [ENGINEERING 3.1](../docs/ENGINEERING.md)에 있습니다.

**⑤ SELinux에서 nginx가 앱(127.0.0.1:8000)에 연결하도록 허용** (처음 한 번)
```bash
sudo setsebool -P httpd_can_network_connect 1
```
이게 없으면 nginx 로그에 `Permission denied`가 남고 화면은 `502 Bad Gateway`가 됩니다.

**⑥ 설정 검사 → nginx 켜기 → 방화벽 열기**
```bash
sudo nginx -t
sudo systemctl enable --now nginx
sudo firewall-cmd --permanent --add-service=https
sudo firewall-cmd --permanent --add-service=http
sudo firewall-cmd --reload
```

**⑦ 확인:** 사용자 PC의 Chrome에서 `https://bangul.회사도메인` 을 열고, 비밀번호를 넣은 뒤 짧은 영상으로 2.4처럼 확인합니다.

### 5.7 운영 중 자주 쓰는 명령
| 하고 싶은 것 | 명령 |
|---|---|
| 켜져 있는지 보기 | `sudo docker ps` |
| 로그 보기 | `sudo docker logs --tail 100 bangul` |
| 로그 계속 보기 | `sudo docker logs -f bangul` (끝내기 `Ctrl+C`) |
| 끄기 | `sudo docker stop bangul` |
| 켜기 | `sudo docker start bangul` |
| 작업 데이터 위치 보기 | `sudo docker volume inspect bangul-data` (`Mountpoint` 항목) |

---

## 6. 업데이트하는 방법

### 6.1 코드만 바뀌었을 때 (`bangul-app.tar`만 보냄)
Windows에서:
```powershell
cd C:\윈도우방울자막; git pull
```
```powershell
cd C:\윈도우방울자막\bangul-subtitle-windows; docker build -t bangul-app .
```
```powershell
docker save -o C:\bangul-tar\bangul-app.tar bangul-app
```
서버에서(5.6 운영 모드로 띄웠던 경우):
```bash
sudo docker load -i bangul-app.tar
sudo docker rm -f bangul
```
그다음 5.6 ①의 `docker run -d ...` 명령을 그대로 다시 실행합니다. 모델 폴더와 `bangul-data`(작업 데이터)는 그대로 남습니다.

### 6.2 모델이 바뀌었을 때 (`bangul-models.tar`만 보냄)
Windows에서 3.3의 `tar` 명령으로 다시 묶어 보내고, 서버에서 5.3을 다시 한 뒤 `sudo docker restart bangul`.

---

## 7. 자주 나는 문제

| 증상 | 원인 | 해결 |
|---|---|---|
| `failed to connect to the docker API at npipe:...` | Docker Desktop이 꺼져 있음 | Docker Desktop을 켜고 Engine running을 기다림 |
| `request returned 500 Internal Server Error ... dockerDesktopLinuxEngine` | `wsl --shutdown` 뒤 도커 엔진이 멈춤 | Docker Desktop을 Quit 후 다시 켬 |
| `failed to read dockerfile: open Dockerfile: no such file` | 폴더 위치가 틀렸거나 파일 이름이 `Dockerfile.txt` | `bangul-subtitle-windows` 폴더에서 실행. 파일 이름 확인 |
| 빌드 중 `dnf install` 단계 실패 | 패키지 서버 일시 장애 | 같은 `docker build` 명령을 다시 실행 |
| 브라우저 `ERR_ADDRESS_INVALID` | `0.0.0.0:8000`으로 접속함 | `http://localhost:8000` 으로 접속 |
| 요약·문제 단계 "CPU 텍스트 분석 생성에 실패했습니다" | 메모리 부족(스왑으로 느려져 시간 초과) | Windows는 1.3처럼 12GB 이상, 가상머신·서버는 RAM을 늘림 |
| Transcribe 자막 단계에서 컨테이너가 꺼짐 | Cohere가 메모리를 약 14GB까지 씀 | RAM 16GB 이상으로 늘리거나 Whisper 사용 |
| Rocky `permission denied` (`/var/lib/containers`) | 일반 사용자로 실행 | 명령 앞에 `sudo` |
| Rocky `netavark: ... invalid type` | podman과 네트워크 부품 버전 불일치 | 4.2의 `dnf upgrade` 명령 |
| 모델을 못 찾음, 모델 폴더 `Permission denied` | SELinux가 막음 | `-v` 끝에 `:ro,z` (z 빠뜨리지 않기) |
| `400 Invalid host` | 접속한 주소가 허용 목록에 없음 | `-e SUBTITLE_ALLOWED_HOSTS=...`에 그 도메인·IP 추가 |
| nginx `502 Bad Gateway` | SELinux가 nginx의 연결을 막음, 또는 앱이 꺼짐 | 5.6 ⑤ 실행, `sudo docker ps`로 앱 확인 |
| 영상 업로드가 `413` | nginx 업로드 한도 | `client_max_body_size 8192m;` 확인 |

---

## 8. 검증 상태와 한계

| 항목 | 상태 | 근거·비고 |
|---|---|---|
| Windows Docker Desktop 빌드·실행, 자막~문제 생성 | ✅ 확인 | 2026-12-07, 이 저장소의 개발 노트북(16GB, WSL 메모리 12GB), 당시 음성 모델 OpenAI Whisper |
| 도커 메모리 8GB에서 요약 실패 | 관측 | 2026-12-02: 앱 최대 5.1GB + llama-server 3.2GB, 스왑 1GB 사용, 요약 요청 15분 한도 초과 |
| 모델을 뺀 이미지 크기 | 관측 | 2026-12-07 빌드: CONTENT SIZE 1.22GB(모델을 넣었던 이전 7.71GB) |
| Cohere용 새 패키지를 넣은 빌드 | ✅ 빌드 성공 | 2026-12-10. Rocky 9 바탕(glibc 2.34)에서 설치됨. Rocky 8(glibc 2.28)은 확인 안 함 |
| 컨테이너 안에서 Cohere Transcribe 자막 | ⬜ 미확인 | 메모리 약 14GB 필요(개발 PC 실측)로 12GB 도커 한도에서는 실패 가능 |
| Rocky 가상머신에서 실행 | ✅ 화면 열림 | 2026-12-10 VirtualBox Rocky, podman 6.1.4. 영상 처리(자막~문제)는 아직 확인 안 함. 실제 서버는 미시험 |
| 인터넷 없이(폐쇄망) 실행 | ⬜ 미시험 | 앱은 실행 중 `HF_HUB_OFFLINE=1`로 외부 접속을 하지 않게 되어 있음 |
| nginx(HTTPS)·SELinux 허용 | ✅ 가상머신에서 확인 | 2026-12-10: http→https 301, 비밀번호 없이 401, 비밀번호로 앱 화면. 처음엔 80번을 IPv4로만 열어 `localhost`(::1) 요청을 nginx 기본 페이지가 받아 200이 나왔고 `listen [::]:80` 추가로 고침 |
| podman 재부팅 자동 시작 | ⬜ 미시험 | |
| NVIDIA GPU | 해당 없음 | 이미지는 CPU 전용(torch `+cpu`, llama-server CPU 빌드) |

알려진 한계
- 앱에 로그인이 없어 nginx `auth_basic` 비밀번호 하나를 모두가 같이 씁니다. 여러 사람이 쓰면 작업 목록을 모두가 함께 보고, 처리는 한 번에 하나씩 순서대로 진행됩니다([MULTI_USER_READINESS](../docs/MULTI_USER_READINESS.md)).
- llama-server는 여러 CPU 세대용 코드를 함께 넣어 빌드했습니다(`GGML_CPU_ALL_VARIANTS`). 서버 CPU에 맞는 것을 실행 시 고릅니다.
- 이미지를 만들 때 인터넷에서 Rocky 바탕 이미지, llama.cpp 소스, Python, 패키지, FFmpeg를 받습니다. 만든 뒤 실행에는 인터넷이 필요 없습니다.
