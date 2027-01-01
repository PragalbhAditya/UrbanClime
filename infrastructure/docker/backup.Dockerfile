# The same major version as the database, or pg_dump refuses.
FROM postgres:19.0-alpine
RUN apk add --no-cache msmtp rclone
COPY infrastructure/backup/backup.sh /usr/local/bin/backup
ENTRYPOINT ["backup"]
CMD ["nightly"]
