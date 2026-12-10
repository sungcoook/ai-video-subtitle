#!/bin/bash
# 방울자막 nginx(HTTPS) 연습 설정: Rocky 가상머신에서 bash nginx-practice.sh 로 실행 (DOCKER_ROCKY.md "가상머신에서 연습하기")
# 같은 폴더의 bangul-practice.conf 를 nginx 설정으로 넣는다. 운영 서버용 설정은 DOCKER_ROCKY.md 5절.
set -e

echo "== 1. nginx 설치 (이미 있으면 건너뜀) =="
sudo dnf install -y nginx

echo "== 2. 방울자막 앱을 서버 안(127.0.0.1:8000)에서만 열리게 실행 =="
sudo docker rm -f bangul 2>/dev/null || true
sudo docker run -d --name bangul --network host \
  -e BANGUL_BIND=127.0.0.1 \
  -e SUBTITLE_ALLOWED_HOSTS=localhost,127.0.0.1,[::1] \
  -v /srv/bangul/models:/app/models:ro,z \
  -v bangul-data:/app/workspace \
  bangul-app

echo "== 3. 임시 인증서(30일) 만들기 =="
sudo mkdir -p /etc/nginx/ssl
sudo openssl req -x509 -nodes -newkey rsa:2048 -days 30 \
  -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost" \
  -keyout /etc/nginx/ssl/bangul.key -out /etc/nginx/ssl/bangul.crt
sudo chmod 600 /etc/nginx/ssl/bangul.key

echo "== 4. nginx 설정 파일 넣기 =="
sudo cp "$(dirname "$0")/bangul-practice.conf" /etc/nginx/conf.d/bangul.conf

echo "== 5. SELinux: nginx 가 앱(8000)에 연결하도록 허용 =="
sudo setsebool -P httpd_can_network_connect 1

echo "== 6. 설정 검사 후 nginx 켜기 =="
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl restart nginx

echo "== 7. 앱이 켜질 때까지 기다리기 (최대 60초) =="
for i in $(seq 1 30); do
  if curl -s -o /dev/null http://127.0.0.1:8000/; then break; fi
  sleep 2
done

echo "== 8. 확인 =="
echo -n "http -> https 이동 (301 기대): "; curl -s -o /dev/null -w "%{http_code}\n" http://localhost/
echo -n "https 앱 화면 (200 기대):       "; curl -k -s -o /dev/null -w "%{http_code}\n" https://localhost/
echo "이제 Firefox 에서 https://localhost 를 여세요."
