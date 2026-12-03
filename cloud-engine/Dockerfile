FROM docker.m.daocloud.io/library/ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN sed -i 's@//.*archive.ubuntu.com@//mirrors.aliyun.com@g; s@//.*security.ubuntu.com@//mirrors.aliyun.com@g' /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || true \
 && apt-get update -qq && apt-get install -y --no-install-recommends python3 python3-pip \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY Pikafish-Linux-x86-64 /app/Pikafish-Linux-x86-64
COPY pikafish.nnue /app/pikafish.nnue
COPY cloud_server.py /app/cloud_server.py
COPY core /app/core
COPY templates /app/templates
RUN pip3 install --break-system-packages -q -i https://mirrors.aliyun.com/pypi/simple/ numpy opencv-python-headless pillow \
 && chmod +x /app/Pikafish-Linux-x86-64
EXPOSE 8017
CMD ["python3", "/app/cloud_server.py", "--port", "8017", \
"--workers", "2", "--threads", "3", "--hash", "256", \
"--engine", "/app/Pikafish-Linux-x86-64", "--nnue", "/app/pikafish.nnue"]

