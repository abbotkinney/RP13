FROM python:3.12-slim
WORKDIR /app
COPY lweb_mcp_v2.py ./
RUN useradd -r -u 10001 lweb && chown -R root:root /app && chmod 0555 /app && chmod 0444 /app/lweb_mcp_v2.py
USER lweb
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python3 -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8080/health'))"
# Inside a container the server must listen on the container's interface; that is an
# explicit choice here (--host 0.0.0.0 --allow-plaintext), never the program default.
# Publish to this machine only:  docker run -p 127.0.0.1:8080:8080 -v ./tok:/run/secrets/lweb:ro \
#   -e LWEB_TOKEN_FILE=/run/secrets/lweb --read-only --cap-drop ALL --security-opt no-new-privileges lweb-mcp
CMD ["python3", "lweb_mcp_v2.py", "--http", "--host", "0.0.0.0", "--allow-plaintext", "--port", "8080"]
