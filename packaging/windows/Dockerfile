# The Windows build machine: Wine with a Windows Python that has Tk, PyInstaller and the launcher's two
# libraries. The Python is python-build-standalone's Windows build (an archive, no installer to run under Wine).
# Built by packaging/windows/build.sh, which passes the archive in and checks its hash first.
# packaging/wine: Wine on a virtual screen (build.sh makes it first).
FROM opendmt3-wine:local
ENV WINEPREFIX=/wine WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml="
COPY pbs.tar.gz /tmp/pbs.tar.gz
# The Windows Python lives at C:\python inside the Wine prefix.
RUN wineboot -i >/dev/null 2>&1; wineserver -w; \
    mkdir -p /wine/drive_c && tar -xzf /tmp/pbs.tar.gz -C /wine/drive_c && rm /tmp/pbs.tar.gz
# Exact versions, so every build bundles the same code. The web libraries are the server's (packaging/docker): the
# launcher runs the site for playing on this PC, and the Windows server package is built from this same Python; with
# them cryptography, cffi and pycparser, which read the trusted authorities' certificates as the image's do, and the
# database servers' drivers (pg8000 with what it needs, PyMySQL), which the server package takes in by name. The
# sign-in libraries (ldap3 and pyasn1, PyJWT) and the cache's driver (redis-py) go into the server package alone:
# the launcher's spec leaves them out (its own server has no outside providers and no services to share a cache).
RUN wine 'C:\python\python.exe' -m pip install --no-warn-script-location --disable-pip-version-check \
        pyinstaller==6.16.0 pillow==11.3.0 velopack==1.2.161 \
        starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 \
        cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 \
        pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3 \
        ldap3==2.9.1 pyasn1==0.6.5 PyJWT==2.15.1 redis==8.1.0 \
        >/tmp/pip.log 2>&1 \
    || (cat /tmp/pip.log; exit 1); wineserver -w
