FROM golang:1.27.4-alpine@sha256:0a5f7fe796599ff487605987432e7619ae45beeb2fba4c2ce0b907879932aebf AS build
RUN apk add --no-cache build-base git ca-certificates
WORKDIR /src
RUN git init && git remote add origin https://github.com/openclaw/wacli.git && git fetch --depth 1 origin 7af3255508e80170921dbebceda6eb3b4d0197cc && git checkout --detach FETCH_HEAD
RUN CGO_ENABLED=1 CGO_CFLAGS="-Wno-error=missing-braces" go build -tags sqlite_fts5 -trimpath -ldflags="-s -w" -o /wacli ./cmd/wacli
FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
RUN apk add --no-cache python3 py3-yaml ca-certificates libgcc tzdata tini && adduser -D -u 10001 reader && mkdir /data /app
COPY --from=build /wacli /usr/local/bin/wacli
COPY LICENSE /usr/share/licenses/openclaw-whatsapp-proxy/LICENSE
COPY licenses/wacli-MIT.txt /usr/share/licenses/wacli/LICENSE
COPY reader /usr/local/bin/reader
RUN chmod 755 /usr/local/bin/reader
COPY attachments.py chatconfig.py statuslog.py app.py service.py sync.py bridge.py smoke.py check.py /app/
ENV HOME=/tmp WACLI_STORE_DIR=/data/session PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
ENTRYPOINT ["/sbin/tini", "--", "/usr/local/bin/reader"]
CMD ["serve"]
