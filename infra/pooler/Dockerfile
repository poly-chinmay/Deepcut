# pgbouncer with the settings of hosted/pgbouncer.ini. infra/release.sh builds it: docker build --build-context hosted=hosted infra/pooler
FROM edoburu/pgbouncer:v1.25.1-p0
COPY --from=hosted pgbouncer.ini /etc/deepcut.ini
COPY --chmod=755 start.sh /start.sh
USER postgres
ENTRYPOINT ["/start.sh"]
