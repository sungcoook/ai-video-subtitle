# 방울자막 앱 이미지(bangul-app): 앱 코드·Python·패키지·llama-server·FFmpeg. 모델 가중치는 넣지 않는다.
# 모델은 서버의 한 폴더(예: /srv/bangul/models)에 미리 두고 실행할 때 읽기 전용으로 연결한다.
#   만들기: docker build -t bangul-app .
#   실행:   docker run -p 8000:8000 -v <모델 폴더>:/app/models:ro -v bangul-data:/app/workspace bangul-app

# ===== 1부: llama-server(요약·목차 엔진)를 리눅스용으로 빌드 =====
FROM rockylinux/rockylinux:9 AS llama
RUN dnf install -y gcc-toolset-13 cmake make tar gzip && dnf clean all
WORKDIR /src
RUN curl -L --fail -o llama.tar.gz https://github.com/ggml-org/llama.cpp/archive/refs/tags/b11789.tar.gz \
 && tar xf llama.tar.gz
WORKDIR /src/llama.cpp-b11789
# 다른 PC(차장님 서버)의 CPU에서도 돌도록 CPU별 버전을 모두 만든다
RUN . /opt/rh/gcc-toolset-13/enable \
 && cmake -B build -DCMAKE_BUILD_TYPE=Release \
      -DBUILD_SHARED_LIBS=ON -DGGML_BACKEND_DL=ON -DGGML_NATIVE=OFF -DGGML_CPU_ALL_VARIANTS=ON \
      -DCMAKE_INSTALL_RPATH='$ORIGIN' -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
      -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_USE_PREBUILT_UI=OFF \
 && cmake --build build --config Release -j"$(nproc)"

# ===== 2부: 앱 이미지. 모델은 넣지 않는다 =====
FROM rockylinux/rockylinux:9
RUN dnf install -y libgomp tar gzip && dnf clean all
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
WORKDIR /app

# 전용 Python 3.12 (python-runtime.txt 의 linux 줄: 파일이름 SHA-256 주소)
COPY python-runtime.txt .
RUN set -- $(grep '^linux ' python-runtime.txt) \
 && curl -L --fail -o /tmp/py.tar.gz "$4" \
 && echo "$3  /tmp/py.tar.gz" | sha256sum -c - \
 && mkdir -p tools && tar -xzf /tmp/py.tar.gz -C tools && rm /tmp/py.tar.gz \
 && tools/python/bin/python3.12 -m venv .venv

# Python 패키지 (torch 는 CPU 전용판)
COPY requirements-windows.txt .
RUN .venv/bin/pip install --disable-pip-version-check \
      --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-windows.txt

# 1부에서 만든 llama-server
COPY --from=llama /src/llama.cpp-b11789/build/bin/ tools/llama/

# 앱 소스(models 폴더는 .dockerignore 로 뺀다). 실행할 때 서버의 모델 폴더를 /app/models 에 연결한다
COPY . .
RUN mkdir -p models && .venv/bin/python -u -B prepare_ffmpeg.py

# 컨테이너가 켜지면 Chrome 없이 서버만 띄운다. 기본 0.0.0.0(시험용 -p 연결).
# 운영 서버는 --network host -e BANGUL_BIND=127.0.0.1 로 앱을 서버 안에만 열고 nginx(HTTPS)가 앞에서 받는다(ENGINEERING 3.1).
EXPOSE 8000
CMD [".venv/bin/python", "-B", "-c", "import os, run_windows as r; r.HOST = os.environ.get('BANGUL_BIND', '0.0.0.0'); r.configure_environment(); raise SystemExit(r.serve(8000))"]
