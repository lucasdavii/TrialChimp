FROM haproxy:3.2.29-trixie@sha256:c7c13243c8cc6793365e823506234e8d03857faa12eef4bedc1ae0cfc0da81a8

COPY haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg
USER 10001:10001
ENTRYPOINT []
CMD ["timeout", "--signal=KILL", "120s", "haproxy", "-db", "-f", "/usr/local/etc/haproxy/haproxy.cfg"]
