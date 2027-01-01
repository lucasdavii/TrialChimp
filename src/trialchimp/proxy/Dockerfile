FROM haproxy:3.2.31-trixie@sha256:8c2b495613c8d6181021046ed1d4601f1b0639706d83fbe3d90d77cac09ddd6a

COPY haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg
USER 10001:10001
ENTRYPOINT []
CMD ["timeout", "--signal=KILL", "120s", "haproxy", "-db", "-f", "/usr/local/etc/haproxy/haproxy.cfg"]
