# Headless real-time Mesen benchmark worker (Render). Build context = repository root.
FROM ubuntu:24.04 AS mesen
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git make build-essential clang zip unzip \
    libsdl2-dev dotnet-sdk-8.0 && rm -rf /var/lib/apt/lists/*
RUN GIT_LFS_SKIP_SMUDGE=1 git clone -q --depth 1 --branch 2.2.1 https://github.com/nesdev-org/mesence /src/mesence
WORKDIR /src/mesence
# Build-only change: drop the Avalonia nightly feed (all packages are on nuget.org).
RUN sed -i 's#https://nuget-feed-nightly.avaloniaui.net/v3/index.json;##' UI/UI.csproj && make -j"$(nproc)" \
    && mkdir -p /opt/mesen && cp bin/linux-x64/Release/linux-x64/publish/* /opt/mesen/ \
    && (cp bin/linux-x64/Release/MesenCore.so /opt/mesen/ 2>/dev/null || true) && echo '{}' > /opt/mesen/settings.json \
    && chmod +x /opt/mesen/Mesen

FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git libsdl2-2.0-0 dotnet-runtime-8.0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=mesen /opt/mesen /opt/mesen
# First run unpacks MesenCore.so / MesenNesDB.txt next to the executable; then reset the portable profile to {}.
RUN cd /opt/mesen && (timeout 60 ./Mesen --testRunner --timeout=3 > /tmp/mesen-init.log 2>&1 || true) \
    && echo '{}' > settings.json && ls /opt/mesen && test -f MesenCore.so && test -f MesenNesDB.txt
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh \
    && uv venv --python 3.13 /opt/venv \
    && uv pip install --python /opt/venv/bin/python numpy==2.2.6 numba==0.68.0 llvmlite==0.50.0
# ROM: the same gym-tetris package the laptop setup uses; the build fails if the image is not the expected one.
RUN uv pip install --python /opt/venv/bin/python --no-deps --target /tmp/gt gym-tetris==4.0.0 \
    && mkdir -p /opt/rom && cp "$(find /tmp/gt -name Tetris.nes | head -n 1)" /opt/rom/Tetris.nes && rm -rf /tmp/gt \
    && echo "acab10f2dbad4d4ef5d56b31cd4cea208bb6e2e2c5dba5eb339d711ec04e3535  /opt/rom/Tetris.nes" | sha256sum -c -
COPY nes-bot /app/nes-bot
COPY benchmark/render /app/render
RUN chmod +x /app/render/*.sh
ENV PATH=/opt/venv/bin:$PATH
CMD ["bash", "/app/render/entrypoint.sh"]
