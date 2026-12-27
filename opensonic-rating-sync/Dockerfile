FROM python:3.15.3-alpine

RUN pip install --no-cache-dir \
        py-opensonic==11.0.0 \
        mutagen==1.48.1

WORKDIR /app

COPY opensonic_rating_sync/ ./opensonic_rating_sync/
COPY run.sh /
RUN chmod a+x /run.sh

LABEL \
    io.hass.type="app" \
    io.hass.arch="aarch64|amd64" \
    io.hass.version="${BUILD_VERSION}" \
    io.hass.name="Navidrome Rating Sync" \
    io.hass.description="Syncing 5-star ratings and favorites (MusicBee LOVE RATING) between audio files and Navidrome. Supported sync modes: two-way, one-way (Files → Navidrome / Navidrome → Files)." \
    io.hass.url="https://github.com/theodorx7/ha-navidrome-rating-sync" \
    org.opencontainers.image.title="Home Assistant App: Navidrome Rating Sync" \
    org.opencontainers.image.description="Syncing 5-star ratings and favorites (MusicBee LOVE RATING) between audio files and Navidrome. Supported sync modes: two-way, one-way (Files → Navidrome / Navidrome → Files)." \
    org.opencontainers.image.source="https://github.com/theodorx7/ha-navidrome-rating-sync" \
    org.opencontainers.image.licenses="MIT"

CMD ["/run.sh"]
