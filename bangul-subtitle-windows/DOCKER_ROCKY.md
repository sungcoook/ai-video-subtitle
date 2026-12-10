# 방울자막 Docker 배포 (Rocky Linux)

Windows PC에서 앱 이미지를 만들어 폐쇄망 Rocky Linux 서버에서 실행하는 방법입니다.
모델 가중치는 이미지에 넣지 않고 서버 폴더에 따로 두어 읽기 전용으로 연결합니다.

```
사용자 Chrome ──https://도메인──▶ nginx (443) ──▶ bangul-app 컨테이너 (127.0.0.1:8000)
                                                        │
                                         /srv/bangul/models (읽기 전용, 모델)
                                         bangul-data 볼륨 (영상·결과·DB)
```

## 전달 파일

| 파일 | 내용 | 크기 | 다시 보낼 때 |
|---|---|---|---|
| `bangul-app.tar` | 앱 이미지 (코드, Python 3.12, CPU torch, llama-server, FFmpeg) | 약 1.2GB | 코드가 바뀔 때 |
| `bangul-models.tar` | `models` 폴더 (`cohere`, `turbo`, `text-analysis`, `harrier`) | 약 8.6GB | 모델이 바뀔 때 |

앱은 컨테이너 안 `/app/models/<모델 이름>`에서 모델을 찾습니다. 서버의 실제 경로는 `-v <경로>:/app/models:ro,z`로만 정하므로 코드에 경로를 적지 않습니다.

## 요구 사항

| | Windows (빌드) | Rocky Linux (실행) |
|---|---|---|
| 프로그램 | Docker Desktop (WSL 2) | docker 또는 podman, nginx |
| 메모리 | WSL 메모리 12GB 이상 | 16GB 이상 권장 (Transcribe가 약 14GB 사용) |
| 디스크 | 여유 30GB | 여유 25GB + 영상 저장 공간 |
| 인터넷 | 필요 | 필요 없음 |

Windows의 WSL 메모리는 `%USERPROFILE%\.wslconfig`에 아래처럼 적고 `wsl --shutdown` 뒤 Docker Desktop을 다시 켭니다. 기본값 8GB에서는 요약 단계가 시간 초과로 실패합니다.
```ini
[wsl2]
memory=12GB
```

## 1. 이미지 만들기 (Windows PowerShell)

```powershell
cd C:\윈도우방울자막; git pull
cd bangul-subtitle-windows
docker build -t bangul-app .
```
처음에는 30분~1시간 걸리고, 이후 코드만 바뀌면 몇 분이면 끝납니다.

로컬에서 확인합니다. 브라우저 주소는 `http://localhost:8000`입니다(`0.0.0.0`은 열리지 않음).
```powershell
docker run --rm -p 8000:8000 -v "${PWD}\models:/app/models:ro" -v bangul-data:/app/workspace bangul-app
```

## 2. 전달 파일 만들기

```powershell
mkdir C:\bangul-tar -Force
docker save -o C:\bangul-tar\bangul-app.tar bangul-app
tar -cf C:\bangul-tar\bangul-models.tar --exclude=qwen3-aligner --exclude=.cache -C C:\윈도우방울자막\bangul-subtitle-windows models
```
USB는 exFAT 또는 NTFS를 씁니다(FAT32는 4GB 초과 파일 불가). 반입 용량 제한이 있으면 `split -b 2G`로 나누고 서버에서 `cat 파일.part-* > 파일`로 합칩니다.

## 3. 서버에 설치 (Rocky Linux)

```bash
# 모델 풀기
sudo mkdir -p /srv/bangul
sudo tar -xf bangul-models.tar -C /srv/bangul
ls /srv/bangul/models          # cohere harrier MODEL_MANIFEST.json text-analysis turbo

# 이미지 불러오기
sudo docker load -i bangul-app.tar
```
podman은 `sudo`로 불러온 이미지를 `sudo`로만 볼 수 있으므로 모든 명령에 `sudo`를 붙입니다.

## 4. 실행

앱은 서버 안(127.0.0.1)에만 열고, 바깥 접속은 nginx가 받습니다.
```bash
sudo docker run -d --name bangul --restart=always --network host \
  -e BANGUL_BIND=127.0.0.1 \
  -e SUBTITLE_ALLOWED_HOSTS=localhost,127.0.0.1,[::1],bangul.example.com \
  -v /srv/bangul/models:/app/models:ro,z \
  -v bangul-data:/app/workspace \
  bangul-app

sudo systemctl enable --now podman-restart.service   # podman: 재부팅 뒤 자동 시작
```
- `SUBTITLE_ALLOWED_HOSTS`에 사용자가 접속할 도메인을 넣습니다. 빠지면 `400 Invalid host`가 납니다.
- `:ro,z`의 `z`는 SELinux 때문에 필요합니다.

## 5. nginx (HTTPS)

도메인(사내 DNS)과 인증서는 전산팀에서 받습니다. 인증서를 `/etc/nginx/ssl/bangul.crt`, `bangul.key`에 두고 `/etc/nginx/conf.d/bangul.conf`를 만듭니다.

```nginx
server {
    listen 80;
    listen [::]:80;
    server_name bangul.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name bangul.example.com;

    ssl_certificate     /etc/nginx/ssl/bangul.crt;
    ssl_certificate_key /etc/nginx/ssl/bangul.key;

    client_max_body_size    8192m;   # 영상 업로드 한도
    proxy_request_buffering off;
    proxy_buffering         off;     # 진행 상황 실시간 표시(SSE)
    proxy_read_timeout      3600s;
    proxy_send_timeout      3600s;

    location = /api/server/shutdown { return 403; }   # '서버 종료'를 바깥에서 막음

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
각 줄의 이유는 [ENGINEERING 3.1](../docs/ENGINEERING.md)에 있습니다. 접속 비밀번호는 두지 않습니다(2026-12-10 결정).

```bash
sudo setsebool -P httpd_can_network_connect 1    # SELinux: nginx → 앱 연결 허용
sudo nginx -t
sudo systemctl enable --now nginx
sudo firewall-cmd --permanent --add-service=http --add-service=https
sudo firewall-cmd --reload
```
사용자 PC의 Chrome에서 `https://bangul.example.com`을 엽니다.

## 업데이트

| 바뀐 것 | Windows | 서버 |
|---|---|---|
| 코드 | 1, 2절의 `docker build`, `docker save` | `docker load` → `docker rm -f bangul` → 4절 `docker run` |
| 모델 | 2절의 `tar` | `/srv/bangul/models` 지우고 다시 풀기 → `docker restart bangul` |

작업 데이터(`bangul-data`)는 컨테이너를 지워도 남습니다.

## 운영 명령

```bash
sudo docker ps                       # 상태
sudo docker logs --tail 100 bangul   # 로그
sudo docker restart bangul           # 다시 시작
sudo tail -20 /var/log/nginx/error.log
```

## 가상머신에서 연습하기 (VirtualBox)

실제 서버 전에 Windows의 VirtualBox Rocky 가상머신으로 같은 과정을 시험합니다.

1. **가상 랜선 꽂기/빼기** (Windows): `& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" controlvm Rocky setlinkstate1 on` (`off`면 폐쇄망 상태)
2. **설치** (랜선을 꽂고): `sudo dnf install -y podman-docker nginx`
3. **파일 옮기기**: Windows에서 파일 서버를 켜 두고, 가상머신에서 `curl -O http://10.0.2.2:9100/<파일>`로 받습니다.
   ```powershell
   cd C:\bangul-tar; & "C:\윈도우방울자막\bangul-subtitle-windows\.venv\Scripts\python.exe" -m http.server 9100
   ```
4. **설치·실행**: 3절을 따릅니다.
5. **nginx 연습**: [`docker-rocky/`](docker-rocky/)의 두 파일을 받아 `bash nginx-practice.sh`를 실행하면 임시 인증서로 `https://localhost`를 띄웁니다.
6. 랜선을 빼고 짧은 영상(3분 이하)으로 처리해 봅니다.

## 문제 해결

| 증상 | 해결 |
|---|---|
| `failed to connect to the docker API` | Docker Desktop을 켜고 Engine running을 기다림 |
| 요약 단계 "CPU 텍스트 분석 생성에 실패했습니다" | 메모리 부족. WSL·서버 메모리를 늘림 |
| `permission denied` (`/var/lib/containers`) | 명령 앞에 `sudo` |
| `netavark: ... invalid type` | `sudo dnf upgrade -y netavark aardvark-dns containers-common conmon crun` |
| 모델 폴더 `Permission denied` | `-v ...:ro,z`의 `z` 확인 |
| `400 Invalid host` | `SUBTITLE_ALLOWED_HOSTS`에 접속 주소 추가 |
| nginx `502 Bad Gateway` | `setsebool` 실행 여부, `docker ps`로 앱 확인 |
| 업로드 `413` | `client_max_body_size` 확인 |
| `http://`가 https로 안 넘어감 | `listen [::]:80;` 확인 |
| 가상머신 `curl: (1) Received HTTP/0.9` | 그 포트를 다른 프로그램이 씀. 다른 포트 사용 |
| 가상머신 `curl: (7) Could not connect` | Windows 파일 서버가 꺼져 있음 |
| 가상머신 `ping`: 대상 호스트에 도달할 수 없음 | 가상 랜선이 빠짐(`setlinkstate1 on`) |

## 검증 상태 (2026-12-10)

| 항목 | 상태 |
|---|---|
| Windows Docker에서 자막~문제 생성 | ✅ 2026-12-07 (Whisper) |
| Cohere 패키지를 포함한 이미지 빌드 | ✅ |
| Rocky 가상머신: 설치, nginx HTTPS 접속, 자막~문제 생성 | ✅ podman 6.1.4 |
| Rocky 가상머신: 랜선을 뺀(폐쇄망) 상태 처리 | ✅ |
| 컨테이너 안 Cohere Transcribe | ✅ 가상머신에서 처리 |
| 실제 서버, 재부팅 자동 시작 | ⬜ 미시험 |

한계: 로그인이 없어 접속한 사람은 모두 같은 작업 목록을 보고, 처리는 한 번에 하나씩 진행됩니다. 이미지는 CPU 전용입니다.
