# One image for the api, the worker and migrate. Build from the top folder: docker build -f hosted/Dockerfile .
FROM ubuntu:24.04 AS engine
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates clang curl lld >/dev/null
COPY engine /src/engine
# The extra certificate is only for networks that look into HTTPS: --secret id=ca,src=their.crt
RUN --mount=type=secret,id=ca if [ -s /run/secrets/ca ]; then export CURL_CA_BUNDLE=/run/secrets/ca SSL_CERT_FILE=/run/secrets/ca; fi; \
    curl -fsSL https://blood-lang.org/install.sh -o /tmp/install.sh && sh /tmp/install.sh --version 0.0.30 && /src/engine/build.sh native

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=UTC
COPY hosted/requirements.txt /tmp/requirements.txt
RUN --mount=type=secret,id=ca if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir --disable-pip-version-check -r /tmp/requirements.txt && rm /tmp/requirements.txt && pip uninstall -y -q --root-user-action=ignore pip      # not needed to run, and it brings old packages of its own
WORKDIR /srv
COPY server server
COPY data/library.json data/library.json
COPY app app
COPY hosted hosted
COPY --from=engine /src/engine/deepcut-engine engine/deepcut-engine
USER 10001
EXPOSE 8000
# keep-alive is longer than the edge's 60 seconds, so the edge never uses a connection that this side is just closing.
CMD ["uvicorn", "--factory", "hosted.app:start", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header", "--timeout-keep-alive", "75", "--timeout-graceful-shutdown", "20", "--limit-concurrency", "200", "--ssl-keyfile", "/run/deepcut/tls.key", "--ssl-certfile", "/run/deepcut/tls.crt"]
