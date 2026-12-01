# The openDMT3 server (game and site) as a container. No game files are inside: the song list (with its jackets and the
# DJ cards) is imported from the owner's own game folder, an archive holding it, or a song list the launcher saved
# (--catalog, or Admin, Song list), and accounts, plays and the installer to hand out live in /data.
#   docker build -f packaging/docker/Dockerfile -t opendmt3-server .
# The first account is made with --add-player (see compose.yaml): the first-run page is for visits from the
# server PC itself, and through Docker's network no visit is.
FROM python:3.12-slim-bookworm
# Where the image comes from, for the registry's page and for tools that look for the source of an image.
LABEL org.opencontainers.image.source="https://github.com/kanggu12/openDMT3" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.title="openDMT3 server"
# Exact versions, so every image runs the same site.
# Pillow keeps the jackets and the DJ cards' pictures in one form when the song list is imported (the launcher bundles
# the same version). cryptography (with cffi and pycparser, what it needs) reads the certificates of the trusted
# authorities and of the site's own (server/trust.py), and signs in to MySQL 8 without TLS. pg8000 (with scramp,
# asn1crypto, python-dateutil and six) and PyMySQL connect to a PostgreSQL, MySQL or MariaDB server (server/db), all
# pure Python. pg8000 1.31.5 and scramp 1.4.17 are the last pair that installs on Python 3.10, the oldest the server
# runs on, where the guide's With Python and CI take these same pins (pg8000 1.31.6 only moved to scramp 1.5.0's way
# of binding a channel, and scramp 1.5.0 needs Python 3.11).
RUN pip install --no-cache-dir starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 \
    cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 \
    pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3
# Signing in through outside providers (server/services/oidc.py, directory.py): LDAP and Active Directory with ldap3 and
# pyasn1, the providers' tokens checked by PyJWT on the cryptography above.
RUN pip install --no-cache-dir ldap3==2.9.1 pyasn1==0.6.5 PyJWT==2.15.1
# The cache the services share (server/services/cache.py): redis-py, pure Python, which speaks to Redis and Valkey
# alike. 8.1.0 is the last release that installs on Python 3.10 (8.2 needs 3.11), so the guide's With Python and CI
# take the same; on this Python 3.12 it brings nothing along (its async-timeout is for Pythons before 3.11.3).
RUN pip install --no-cache-dir redis==8.1.0
# The official 7-Zip, which opens an archive holding the game (.zip, .7z, .rar, split ones; the distribution's p7zip
# cannot open RAR5): the release OpenDMTQ's tools pin, for the image's own processor (the release image is made for
# amd64 and arm64), each checked against the hash of the copy that was tested. Its licence stays in the image with it.
# TARGETARCH is set by Docker's builder (BuildKit) to the architecture the image is built for; a default here would
# take its place, and an arm64 image would carry the amd64 program.
ARG TARGETARCH
ADD --chmod=0644 --checksum=sha256:4ca3b7c6f2f67866b92622818b58233dc70367be2f36b498eb0bdeaaa44b53f4 \
    https://www.7-zip.org/a/7z2501-linux-x64.tar.xz /tmp/7z-amd64.tar.xz
ADD --chmod=0644 --checksum=sha256:39c5140f02ce4436599303c59a149f654cb1bbc47cdc105a942120d747ae040d \
    https://www.7-zip.org/a/7z2501-linux-arm64.tar.xz /tmp/7z-arm64.tar.xz
# Unpacked with Python's own reader (the slim image has no xz program): the program for this architecture, then its
# licence and readme; an architecture with no 7-Zip of its own stops the build here, not the first archive later.
RUN python -c "import tarfile; t = tarfile.open('/tmp/7z-${TARGETARCH}.tar.xz'); t.extract('7zz', '/usr/local/bin', \
filter='data'); [t.extract(n, '/usr/local/share/doc/7-zip', filter='data') for n in ('License.txt', 'readme.txt')]" \
    && chmod 0755 /usr/local/bin/7zz && rm /tmp/7z-*.tar.xz \
    && /usr/local/bin/7zz i >/dev/null
# The server runs as its own user, not root.
RUN useradd --create-home --uid 4725 opendmt3 && mkdir /data && chown opendmt3 /data
COPY --chown=opendmt3 opendmt3 /app/opendmt3
# The package's bytecode, made now: the server never writes it (PYTHONDONTWRITEBYTECODE below), so without it every
# start compiled every module again (the server's imports took 286 ms, 230 with it, the median of 7 on a busy PC).
# Checked by nothing at start (unchecked hash): the image's sources never change, and a tree mounted over
# /app/opendmt3 brings its own folders.
RUN python -m compileall -q --invalidation-mode unchecked-hash /app/opendmt3
# openDMT3's own licence beside the package, where the site's Licenses page reads it (server/web/common.py).
COPY --chown=opendmt3 LICENSE /app/LICENSE
WORKDIR /app
USER opendmt3
# OPENDMT3_IN_CONTAINER: the server sees only the folders its compose file gives it (the Song list tab names the
# command for any other folder instead of showing a folder browser). MALLOC_ARENA_MAX: the C library's memory in two
# pools for all of the server's threads (the site's workers, the game server's database thread), not one a thread:
# with one a thread the server held 155 MB after 20 visitors at once (43 MB before it had threads), memory each
# thread's pool keeps once it is freed. OPENDMT3_OPS_HOST: the operations port (4729: health checks, the metrics) on
# the container's every address, so a probe or a scrape from beside it reaches it; compose publishes it nowhere.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENDMT3_IN_CONTAINER=1 MALLOC_ARENA_MAX=2 OPENDMT3_OPS_HOST=0.0.0.0
VOLUME /data
# 4725: the game connects here. 4730: the site and the launcher's API.
EXPOSE 4725 4730
# The site's port: OPENDMT3_WEB_PORT when compose.yaml gives another one (./dmt3 ports), else 4730.
# Alive: the operations port's /health/live, which every service of a split answers (the game's has no site), else
# the site's /health (a run with no operations port): opendmt3/server/alive.py.
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-m", "opendmt3.server.alive"]
ENTRYPOINT ["python", "-m", "opendmt3.server", "--data", "/data", "--host", "0.0.0.0"]
