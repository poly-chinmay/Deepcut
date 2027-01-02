# pgbouncer with the settings of hosted/pgbouncer.ini. infra/release.sh builds it: docker build --build-context hosted=hosted infra/pooler
# The same image as in compose.yaml, which the tests use
FROM edoburu/pgbouncer:latest@sha256:60da975e9d47dd4785df5f855ee803dd54a185cc9509a6c81497b18756cabc08
COPY --from=hosted pgbouncer.ini /etc/deepcut.ini
COPY --chmod=755 start.sh /start.sh
USER postgres
ENTRYPOINT ["/start.sh"]
