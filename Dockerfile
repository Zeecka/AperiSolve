# ==========================
# Stage 1 : Builder (download OpenStego)
# ==========================
FROM python:3.15-slim AS builder

# Install wget only to download OpenStego
RUN apt-get update && apt-get install -y --no-install-recommends \
    wget git build-essential golang-go \
    && rm -rf /var/lib/apt/lists/*

# Download OpenStego, verified against its known-good checksum (the release
# carries no published digest upstream; this pins to the artifact fetched and
# measured at ZEL-442) so a compromised release/CDN swap is caught at build
# time rather than silently shipped.
RUN wget https://github.com/syvaidya/openstego/releases/download/openstego-0.8.6/openstego_0.8.6-1_all.deb \
    -O /tmp/openstego.deb \
    && echo "821c4a1e190e994659b05a6c8142d14568204675b431c9e7278b379934a1d34a  /tmp/openstego.deb" | sha256sum -c -

# Clone and build jsteg from source (pinned commit: reproducible builds)
RUN git clone https://github.com/lukechampine/jsteg.git /tmp/jsteg \
    && git -C /tmp/jsteg checkout cf206c26c711db215c11cb61bb479113ae8be275
RUN cd /tmp/jsteg && \
    go build -o /usr/local/bin/jsteg ./cmd/jsteg && \
    rm -rf /tmp/jsteg

# Builder stage - add after other tool compilations (pinned commit)
RUN git clone https://github.com/h3xx/jphs.git /tmp/jphs \
    && git -C /tmp/jphs checkout 33a11e1bad146f5e9c0d3fe6475812a1cedb9b7e
# Vendored autotools helper scripts (docker/) so configure recognizes aarch64
# without a build-time download: git.savannah.gnu.org is flaky/rate-limited,
# and a failed `wget -O` truncates the script, breaking configure entirely.
COPY docker/config.guess docker/config.sub /tmp/jphs/jpeg-8a/
RUN cd /tmp/jphs/jpeg-8a \
    && chmod +x config.guess config.sub \
    && ./configure && make
RUN cd /tmp/jphs && sed -i 's/open(seekfilename,O_WRONLY|O_TRUNC|O_CREAT)/open(seekfilename,O_WRONLY|O_TRUNC|O_CREAT, 0644)/' jpseek.c
RUN cd /tmp/jphs \
    && sed -i 's/^LIBS = .*/JPEG_OBJS = $(filter-out jpeg-8a\/cjpeg.o jpeg-8a\/djpeg.o jpeg-8a\/jpegtran.o jpeg-8a\/rdjpgcom.o jpeg-8a\/wrjpgcom.o,$(wildcard jpeg-8a\/\*.o))/' Makefile \
    && sed -i 's/^LDFLAGS = .*/LDFLAGS =/' Makefile \
    && sed -i 's/^jphide: \(.*\)$/jphide: \1 $(JPEG_OBJS)/' Makefile \
    && sed -i 's/^jpseek: \(.*\)$/jpseek: \1 $(JPEG_OBJS)/' Makefile
RUN cd /tmp/jphs && make all
RUN cd /tmp/jphs && cp jphide jpseek /usr/local/bin/
RUN rm -rf /tmp/jphs

# ==========================
# Stage 2 : Image runtime minimale
# ==========================
FROM python:3.15-slim

WORKDIR /app

# Install uv binary
COPY --from=ghcr.io/astral-sh/uv:0.8.22 /uv /uvx /bin/

# Install runtime + stego tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    expect \
    default-jre \
    file \
    ruby \
    zip \
    p7zip-full \
    binwalk \
    foremost \
    exiftool \
    steghide \
    binutils \
    outguess \
    pngcheck \
    ffmpeg \
    poppler-utils \
    graphicsmagick \
    graphicsmagick-imagemagick-compat \
    && gem install zsteg -v 0.2.14 \
    && rm -rf /var/lib/apt/lists/*

# StegoVeritas in an isolated venv so its pip-pulled `binwalk` dependency never
# shadows the apt `binwalk` binary used by the binwalk analyzer. The venv is
# intentionally NOT on PATH; the analyzer calls /opt/stegoveritas-venv/bin/python
# by absolute path. Nine pinned packages, installed from hashes with no
# dependency resolution (docker/stegoveritas-requirements.txt): no unpinned
# `pip install`, and no `stegoveritas_install_deps` (it only apt-installs
# exiftool, 7z and foremost, already installed above).
COPY docker/stegoveritas-requirements.txt /tmp/stegoveritas-requirements.txt
RUN UV_PYTHON_DOWNLOADS=never uv venv --python /usr/local/bin/python3 /opt/stegoveritas-venv \
    && uv pip install --python /opt/stegoveritas-venv/bin/python \
        --no-deps --require-hashes -r /tmp/stegoveritas-requirements.txt \
    && rm /tmp/stegoveritas-requirements.txt

# The driver calls StegoVeritas' per-operation functions (never its CLI, which
# would recompute the bit planes in an unbounded pool). The self-test builds
# tiny RGB, palette, RGBA and gray images plus GIF and APNG animations and
# asserts the outputs: a StegoVeritas or Pillow release that breaks the driver
# fails the build here instead of at the first deep submission.
COPY docker/stegoveritas_driver.py /opt/stegoveritas/driver.py
RUN /opt/stegoveritas-venv/bin/python -I /opt/stegoveritas/driver.py --selftest

# Install OpenStego
COPY --from=builder /tmp/openstego.deb /tmp/openstego.deb
RUN dpkg -i /tmp/openstego.deb || apt-get install -f -y --no-install-recommends \
    && rm -rf /tmp/openstego.deb \
    && rm -rf /var/lib/apt/lists/*

# Copy Python package metadata and app
COPY pyproject.toml uv.lock ./
COPY aperisolve/ ./aperisolve/
COPY aperisolve_mcp/ ./aperisolve_mcp/

# Install Python dependencies from pyproject.toml. The `mcp` extra is part of
# the image because one image serves every compose service, including `mcp`
# (python -m aperisolve_mcp). The web app, worker and cron never import
# aperisolve_mcp, so this only adds packages to the image, never to their
# process.
# editable_mode=compat: the project is on sys.path as the absolute /app. The
# default editable finder appends a *relative* sys.path entry, which every
# Python analyzer child resolves against its cwd, the job folder: a folder of
# that name planted there would have its sitecustomize.py imported.
RUN uv sync --frozen --no-dev --extra mcp --config-setting editable_mode=compat
ENV PATH="/app/.venv/bin:$PATH"

# Compile gettext catalogs (source .po files are committed; .mo are built)
RUN pybabel compile -d aperisolve/translations

# Copy jphide and jsteg binaries
COPY --from=builder /usr/local/bin/jphide /usr/local/bin/jphide
COPY --from=builder /usr/local/bin/jpseek /usr/local/bin/jpseek
COPY --from=builder /usr/local/bin/jsteg /usr/local/bin/jsteg

# Vendored pdfid.py (Didier Stevens, v0.2.10; docker/) for PDF triage. Vendored
# rather than downloaded at build time: didierstevens.com is frequently
# unreachable, and a failed wget used to silently drop pdfid from the image and
# skip the prod deploy. Shebang is pre-normalized to python3 (slim has no bare
# `python`).
COPY docker/pdfid.py /usr/local/bin/pdfid
RUN chmod +x /usr/local/bin/pdfid

# Run as a fixed-uid non-root user: a popped analyzer tool (binwalk, jpseek,
# ...) then has no path to root even inside its own container. The `initdb`
# service runs as root once (compose.yml) to chown the two named volumes
# (apresults, apremoved) before web/worker/cron start as this user.
#
# Home directory is /tmp, not /nonexistent: several analyzer tools (notably
# OpenStego, a JVM app) resolve their home directory via getpwuid() -- the
# /etc/passwd entry -- rather than the HOME env var SUBPROCESS_ENV sets
# (base_analyzer.py), so the two must agree. /tmp is the tmpfs mount every
# hardened service already carries (compose.yml), so it is always writable.
RUN groupadd --gid 10001 aperisolve \
    && useradd --uid 10001 --gid aperisolve --home-dir /tmp --no-create-home \
       --shell /usr/sbin/nologin aperisolve \
    && chown -R aperisolve:aperisolve /app
USER aperisolve

# Command to start. `exec` makes gunicorn PID 1 so it receives SIGTERM and
# drains in-flight requests on `docker stop` instead of being SIGKILLed
# (shell form is kept for the ${WEB_WORKERS} expansion).
CMD exec gunicorn -w ${WEB_WORKERS:-8} -b 0.0.0.0:5000 --access-logfile - --error-logfile - --log-level info --capture-output aperisolve.utils.wsgi:application
