# Experimental blank Gaming desktop; not bookable.
# No Steam launcher/installer, games, account or proprietary client bundled.
# Renter installs permitted software after explicit acceptance in an isolated
# session. The container health check covers the local Selkies endpoint.
# Base image dependency and transitive licenses remain subject to review.
FROM linuxserver/webtop@sha256:1bd141d5d7aaf3e98e47b7d9665f50657d1628617b4ef47bc3bbd43d726fd77e

COPY healthcheck.sh /opt/gpubnb/gaming-healthcheck.sh
HEALTHCHECK --interval=5s --timeout=6s --start-period=30s --retries=12 \
  CMD ["/bin/sh", "/opt/gpubnb/gaming-healthcheck.sh"]
