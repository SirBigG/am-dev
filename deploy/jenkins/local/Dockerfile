FROM docker:29-dind
RUN apk add --no-cache bash curl openssh util-linux
COPY boot.sh /usr/local/bin/staging-boot
ENTRYPOINT ["/bin/sh", "/usr/local/bin/staging-boot"]
