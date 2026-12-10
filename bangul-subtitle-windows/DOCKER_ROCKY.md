# 방울스튜디오 서버 설치 안내 (Rocky Linux · Docker)

폐쇄망 Rocky Linux 서버에 방울스튜디오를 Docker 컨테이너로 설치하는 절차입니다.
설치에는 인터넷이 필요 없습니다.

## 구성

```
사용자 PC (Chrome)
      │  https://bangul.회사.kr
      ▼
nginx (443, HTTPS 인증서)
      │  http://127.0.0.1:8000  (서버 내부)
      ▼
bangul-app 컨테이너 ── /srv/bangul/models   AI 모델 (읽기 전용)
                   └─ bangul-data 볼륨      업로드 영상, 결과, DB
```

- 앱 컨테이너는 서버 내부(127.0.0.1)에서만 열리고, 외부 접속은 nginx가 HTTPS로 받습니다.
- 모델은 이미지에 포함하지 않고 서버 폴더에 두어 컨테이너에 읽기 전용으로 연결합니다. 코드가 바뀌면 앱 이미지만 교체합니다.
- 작업 데이터는 `bangul-data` 볼륨에 저장되어 컨테이너를 지우거나 교체해도 유지됩니다.

## 전달 파일

| 파일 | 내용 | 크기 |
|---|---|---|
| `bangul-app.tar` | 앱 이미지 (앱 코드, Python 3.12, PyTorch CPU, llama-server, FFmpeg) | 약 1.2GB |
| `bangul-models.tar` | AI 모델: 음성 인식 `cohere`·`turbo`, 텍스트 분석 `text-analysis`, 임베딩 `harrier` | 약 8.6GB |
| `SHA256SUMS.txt` | 두 파일의 SHA-256 확인값 | - |

## 사전 준비

서버 담당자·전산팀에서 미리 준비해야 하는 항목입니다.

| 항목 | 요구 사항 |
|---|---|
| OS | Rocky Linux 9 이상, x86_64 |
| CPU / 메모리 | 메모리 16GB 이상 권장 (음성 인식 Transcribe가 처리 중 약 14GB 사용). GPU 불필요 |
| 디스크 | 여유 25GB 이상 + 업로드 영상·결과 저장 공간 |
| 컨테이너 | docker 또는 podman (`podman-docker` 설치 시 `docker` 명령 사용 가능) |
| 웹 서버 | nginx |
| 도메인 | 사내 DNS에 `bangul.회사.kr → 서버 IP` 등록 |
| 인증서 | 해당 도메인의 HTTPS 인증서(`.crt`)와 개인 키(`.key`) |
| 방화벽 | 80, 443 포트 허용 |

> 아래 명령의 `bangul.회사.kr`은 실제 도메인으로 바꿔 입력합니다.
> podman은 `sudo`로 불러온 이미지를 `sudo`로만 볼 수 있으므로 모든 명령에 `sudo`를 붙입니다.

## 설치

### 0. 파일 확인

전달 파일이 있는 폴더에서 실행합니다. 두 파일 모두 `OK`가 나와야 합니다.
```bash
sha256sum -c SHA256SUMS.txt
```

### 1. 모델 풀기

```bash
sudo mkdir -p /srv/bangul
sudo tar -xf bangul-models.tar -C /srv/bangul
ls /srv/bangul/models
```
`cohere  harrier  MODEL_MANIFEST.json  text-analysis  turbo`가 보이면 됩니다.
다른 경로(예: NAS)를 쓰려면 3단계의 `-v` 앞부분을 그 경로로 바꿉니다.

### 2. 이미지 불러오기

```bash
sudo docker load -i bangul-app.tar
sudo docker images
```
목록에 `bangul-app`이 보이면 됩니다.

### 3. 앱 실행

```bash
sudo docker run -d --name bangul --restart=always --network host \
  -e BANGUL_BIND=127.0.0.1 \
  -e SUBTITLE_ALLOWED_HOSTS=localhost,127.0.0.1,[::1],bangul.회사.kr \
  -v /srv/bangul/models:/app/models:ro,z \
  -v bangul-data:/app/workspace \
  bangul-app
```

| 옵션 | 설명 |
|---|---|
| `-d --name bangul` | 백그라운드 실행, 컨테이너 이름 `bangul` |
| `--restart=always` | 비정상 종료 시 자동 재시작 |
| `--network host` + `BANGUL_BIND=127.0.0.1` | 앱을 서버 내부 `127.0.0.1:8000`에만 엶 |
| `SUBTITLE_ALLOWED_HOSTS` | 접속을 허용할 주소. 사용자 접속 도메인을 반드시 포함 (없으면 `400 Invalid host`) |
| `-v /srv/bangul/models:/app/models:ro,z` | 모델 폴더를 읽기 전용으로 연결. `z`는 SELinux 접근 허용 |
| `-v bangul-data:/app/workspace` | 작업 데이터 저장 볼륨 |

podman을 쓰는 경우 서버 재부팅 뒤 자동 시작을 켭니다(docker는 불필요).
```bash
sudo systemctl enable --now podman-restart.service
```

앱이 켜졌는지 확인합니다. 시작에 10~20초 걸리며 `200`이 나오면 됩니다.
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/
```

### 4. nginx 설정 (HTTPS)

**인증서 배치**
```bash
sudo mkdir -p /etc/nginx/ssl
sudo cp bangul.crt bangul.key /etc/nginx/ssl/
sudo chmod 600 /etc/nginx/ssl/bangul.key
```

**설정 파일** `/etc/nginx/conf.d/bangul.conf`
```nginx
server {
    listen 80;
    listen [::]:80;
    server_name bangul.회사.kr;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name bangul.회사.kr;

    ssl_certificate     /etc/nginx/ssl/bangul.crt;
    ssl_certificate_key /etc/nginx/ssl/bangul.key;

    client_max_body_size    8192m;   # 영상 업로드 한도 (앱 기본 8192MB)
    proxy_request_buffering off;     # 대용량 업로드를 바로 앱으로 전달
    proxy_buffering         off;     # 처리 진행 상황(SSE) 실시간 전달
    proxy_read_timeout      3600s;
    proxy_send_timeout      3600s;

    location = /api/server/shutdown { return 403; }   # 외부에서 서버 종료 차단

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host              $http_host;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
`Host`, `X-Forwarded-*` 헤더는 앱의 보안 검사(같은 출처 확인, 접속자 IP 판별)에 필요하므로 그대로 둡니다. 근거는 [ENGINEERING 3.1](../docs/ENGINEERING.md)에 있습니다.

**적용**
```bash
sudo setsebool -P httpd_can_network_connect 1     # SELinux: nginx → 앱 연결 허용
sudo nginx -t
sudo systemctl enable --now nginx
sudo firewall-cmd --permanent --add-service=http --add-service=https
sudo firewall-cmd --reload
```

### 5. 접속 확인

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://bangul.회사.kr/     # 301 (HTTPS로 이동)
curl -s -o /dev/null -w "%{http_code}\n" https://bangul.회사.kr/    # 200
```
사용자 PC의 Chrome에서 `https://bangul.회사.kr`에 접속해 짧은 영상으로 자막부터 문제 생성까지 처리되는지 확인합니다.
별도 로그인은 없습니다.

## 운영

| 작업 | 명령 |
|---|---|
| 상태 확인 | `sudo docker ps` |
| 앱 로그 | `sudo docker logs --tail 100 bangul` |
| 앱 재시작 | `sudo docker restart bangul` |
| 앱 중지 / 시작 | `sudo docker stop bangul` / `sudo docker start bangul` |
| nginx 로그 | `sudo tail -50 /var/log/nginx/error.log` |
| 작업 데이터 위치 | `sudo docker volume inspect bangul-data` (`Mountpoint`) |

## 업데이트

**앱(코드) 업데이트** — 새 `bangul-app.tar`를 받은 경우
```bash
sudo docker load -i bangul-app.tar
sudo docker rm -f bangul
```
그다음 [3. 앱 실행](#3-앱-실행)의 `docker run` 명령을 다시 실행합니다. 모델과 작업 데이터는 유지됩니다.

**모델 업데이트** — 새 `bangul-models.tar`를 받은 경우
```bash
sudo rm -rf /srv/bangul/models
sudo tar -xf bangul-models.tar -C /srv/bangul
sudo docker restart bangul
```

## 문제 해결

| 증상 | 원인 | 조치 |
|---|---|---|
| `permission denied` (`/var/lib/containers`) | 일반 사용자로 podman 실행 | 명령 앞에 `sudo` |
| `netavark: ... invalid type` | podman 구성 요소 버전 불일치 | `sudo dnf upgrade -y netavark aardvark-dns containers-common conmon crun` |
| 모델을 찾지 못함, 모델 폴더 `Permission denied` | SELinux가 볼륨 접근 차단 | `-v` 옵션 끝의 `:ro,z` 확인 |
| `400 Invalid host` | 접속 주소가 허용 목록에 없음 | `SUBTITLE_ALLOWED_HOSTS`에 도메인 추가 후 컨테이너 재생성 |
| `502 Bad Gateway` | SELinux가 nginx 연결 차단, 또는 앱 중지 | `setsebool` 실행 여부, `docker ps` 확인 |
| 업로드 시 `413` | nginx 업로드 한도 | `client_max_body_size` 확인 |
| `http://` 접속이 HTTPS로 이동하지 않음 | IPv6 listen 누락 | `listen [::]:80;` 확인 |
| 요약 단계 "CPU 텍스트 분석 생성에 실패했습니다" | 메모리 부족으로 처리 시간 초과 | 서버 메모리 확인, 다른 작업 종료 |
| 음성 인식(Transcribe) 중 컨테이너 종료 | 메모리 부족 | 메모리 16GB 이상 확보, 또는 Whisper 모델 선택 |

## 이미지 만들기 (개발 PC, Windows)

전달 파일은 인터넷이 되는 Windows PC에서 만듭니다. Docker Desktop(WSL 2)이 필요하며,
`%USERPROFILE%\.wslconfig`에 `[wsl2]` / `memory=12GB`를 설정해야 요약 단계가 시간 초과 없이 동작합니다.

```powershell
cd C:\윈도우방울자막; git pull
cd bangul-subtitle-windows
docker build -t bangul-app .

mkdir C:\bangul-tar -Force
docker save -o C:\bangul-tar\bangul-app.tar bangul-app
tar -cf C:\bangul-tar\bangul-models.tar --exclude=qwen3-aligner --exclude=.cache -C C:\윈도우방울자막\bangul-subtitle-windows models

cd C:\bangul-tar
Get-FileHash bangul-app.tar, bangul-models.tar -Algorithm SHA256 | ForEach-Object { "$($_.Hash.ToLower())  $(Split-Path $_.Path -Leaf)" } | Set-Content -Encoding ascii SHA256SUMS.txt
```
- 첫 빌드는 30분~1시간, 이후 코드만 바뀌면 몇 분 걸립니다. 이미지 구성은 [`Dockerfile`](Dockerfile), 제외 목록은 [`.dockerignore`](.dockerignore)에 있습니다.
- 반입 시스템에 파일 크기 제한이 있으면 `split -b 2G 파일 파일.part-`로 나누고 서버에서 `cat 파일.part-* > 파일`로 합칩니다. USB는 exFAT 또는 NTFS를 씁니다.

## 검증 및 제한 사항

**검증 (2026-12-10)**
- Windows Docker Desktop: 빌드, 자막~문제 생성
- Rocky Linux 가상머신(VirtualBox, podman 6.1.4): 설치, nginx HTTPS 접속, 네트워크를 끊은 상태에서 자막~문제 생성, Cohere Transcribe 처리
- 미검증: 실제 서버 설치, 서버 재부팅 뒤 자동 시작

**제한 사항**
- 로그인 기능이 없어 접속한 사용자는 모두 같은 작업 목록을 공유합니다.
- 처리는 한 번에 하나씩 순서대로 진행됩니다.
- CPU 전용 이미지입니다(GPU 미사용).
