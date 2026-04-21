FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PATH=/home/user/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git openssh-client \
        python3 python3-pip python3-venv \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g @anthropic-ai/claude-code

ARG USER_UID=1000
ARG USER_GID=1000

RUN (getent passwd ${USER_UID} && userdel -r "$(getent passwd ${USER_UID} | cut -d: -f1)") || true \
    && (getent group ${USER_GID} && groupdel "$(getent group ${USER_GID} | cut -d: -f1)") || true \
    && groupadd --gid ${USER_GID} user \
    && useradd --create-home --shell /bin/bash --uid ${USER_UID} --gid ${USER_GID} user \
    && mkdir -p /workspace /provenance /data \
    && chown -R user:user /workspace /provenance

RUN pip install --break-system-packages --no-cache-dir \
        ipython jupyter-console \
        numpy scipy matplotlib \
        ase pyyaml

USER user
WORKDIR /workspace

CMD ["bash", "-l"]
