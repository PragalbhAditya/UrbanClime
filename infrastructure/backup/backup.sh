#!/bin/sh
# Copies the database and the stored files, proves that the copy can be restored, and restores it.
#
#   backup now              copy everything, then check the copy
#   backup check [NAME]     restore a copy next to the real database and look for every file it needs
#   backup list             the copies there are
#   backup restore NAME     put a copy back; the database it replaces is kept under another name
#   backup nightly          wait, and run "now" once a day at BACKUP_AT
set -eu
umask 077
: "${KEEP_DAYS:=30}" "${BACKUP_AT:=20:30}" "${S3_BUCKET:?}" "${PGDATABASE:?}"
export RCLONE_CONFIG_STORE_TYPE=s3 RCLONE_CONFIG_STORE_PROVIDER=SeaweedFS RCLONE_CONFIG=/tmp/rclone.conf
export RCLONE_CONFIG_STORE_ENDPOINT="$S3_ENDPOINT_URL" RCLONE_CONFIG_STORE_ACCESS_KEY_ID="$S3_ACCESS_KEY"
export RCLONE_CONFIG_STORE_SECRET_ACCESS_KEY="$S3_SECRET_KEY"
STORE="store:$S3_BUCKET"
mkdir -p /backups/database /backups/files /backups/removed

# Names of our own making only, so nothing odd reaches a path or a statement.
known() {
  case "$1" in *[!0-9TZ-]*) echo "There is no copy called '$1'." >&2; exit 1 ;; esac
  if [ ! -f "/backups/database/$1.dump" ]; then echo "There is no copy called '$1'." >&2; exit 1; fi
}

sql() { psql --no-psqlrc --quiet --tuples-only --no-align --set ON_ERROR_STOP=1 "$@"; }

# What is stored under a name never changes, so a file with the same name and size is the same file.
transfer() { rclone --size-only --fast-list "$@"; }

# The size and name of every file that the database $1 lists. A run's input has no size there.
listed() {
  sql --dbname="$1" <<'SQL'
SELECT size_bytes || ' ' || storage_key FROM project_files
UNION SELECT size_bytes || ' ' || storage_key FROM weather_datasets
UNION SELECT size_bytes || ' ' || storage_key FROM simulation_outputs
UNION SELECT '- ' || input_key FROM simulation_jobs;
SQL
}

now() {
  name=$(date -u +%Y-%m-%dT%H%M%SZ)
  # Files first, then the database, then files added meanwhile: so the copy has every file the database knows.
  # A file that customers deleted moves aside, and goes for good after KEEP_DAYS.
  transfer sync "$STORE" /backups/files --backup-dir "/backups/removed/$name"
  pg_dump --format=custom --file="/backups/database/unfinished"
  transfer copy "$STORE" /backups/files
  mv /backups/database/unfinished "/backups/database/$name.dump"
  check "$name" fresh # when this fails, nothing old is cleared away
  find /backups/database -name '*.dump' -mtime "+$KEEP_DAYS" -delete
  find /backups/removed -mindepth 1 -maxdepth 1 -mtime "+$KEEP_DAYS" -exec rm -r {} +
  if [ -n "${BACKUP_REMOTE:-}" ]; then rclone sync /backups "$BACKUP_REMOTE"; fi
  touch /backups/last-success
  echo "Copied and checked: $name"
}

# ponytail: restores the whole database every night. Once that takes too long, check once a week.
check() {
  name=${1:-$(list | tail -1)}
  known "$name"
  dropdb --if-exists --force backup_check
  createdb backup_check
  pg_restore --dbname=backup_check --exit-on-error "/backups/database/$name.dump"
  listed backup_check > /tmp/wanted
  people=$(sql --dbname=backup_check --command 'SELECT count(*) FROM users')
  dropdb --force backup_check
  # A copy just made needs only what is stored now. An older one can also need files that moved aside since.
  places=/backups/files
  if [ "${2:-}" != fresh ]; then places="$places /backups/removed/*"; fi
  for place in $places; do
    if [ -d "$place" ]; then (cd "$place" && find . -type f -exec stat -c '%s %n' {} +); fi
  done | sed 's|^\([0-9]*\) \./|\1 |' > /tmp/there
  awk '
    { size = $1; key = substr($0, length(size) + 2) }
    FILENAME == "/tmp/there" { sizes[key] = sizes[key] " " size " "; next }
    !(key in sizes) || (size != "-" && !index(sizes[key], " " size " ")) {
      bad = 1
      print "Missing or cut short: " key
    }
    END { exit bad }
  ' /tmp/there /tmp/wanted >&2
  echo "$name can be restored: $people accounts and all $(($(wc -l < /tmp/wanted))) files."
}

list() { find /backups/database -name '*.dump' -exec basename {} .dump \; | sort; }

restore() {
  known "$1"
  others=$(sql --dbname=postgres --command \
    "SELECT count(*) FROM pg_stat_activity WHERE datname = '$PGDATABASE' AND pid <> pg_backend_pid()")
  if [ "$others" != 0 ]; then
    echo "The app is still using the database. Stop the api and the workers first." >&2
    exit 1
  fi
  dropdb --if-exists --force restoring
  createdb restoring
  pg_restore --dbname=restoring --exit-on-error "/backups/database/$1.dump"
  # Who had signed out since, or used a link to reset a password, would find both working again.
  sql --dbname=restoring --command 'DELETE FROM sessions' --command 'DELETE FROM auth_tokens'
  # Only what this database lists: other files here were deleted by customers.
  listed restoring > /tmp/all
  cut -d ' ' -f 2- /tmp/all > /tmp/wanted
  rclone mkdir "$STORE"
  for from in /backups/files /backups/removed/*; do
    if [ -d "$from" ]; then transfer copy "$from" "$STORE" --ignore-existing --files-from-raw /tmp/wanted; fi
  done
  aside="${PGDATABASE}_before_$(date -u +%Y%m%d%H%M%S)"
  sql --dbname=postgres --single-transaction \
    --command "ALTER DATABASE \"$PGDATABASE\" RENAME TO \"$aside\"" \
    --command "ALTER DATABASE restoring RENAME TO \"$PGDATABASE\""
  echo "Restored $1. The database it replaced is now called $aside."
}

tell() {
  address=$(printf %s "$MAIL_FROM" | sed 's/.*<\(.*\)>.*/\1/')
  set -- --host="$SMTP_HOST" --port="$SMTP_PORT" --from="$address"
  if [ "${SMTP_STARTTLS:-true}" = true ]; then set -- "$@" --tls=on --tls-starttls=on; fi
  if [ -n "${SMTP_USER:-}" ]; then
    set -- "$@" --auth=on --user="$SMTP_USER" --passwordeval='printenv SMTP_PASSWORD'
  fi
  {
    printf 'From: %s\nTo: %s\nSubject: UrbanClime error: the backup failed\n\n' "$MAIL_FROM" "$ERROR_EMAILS_TO"
    tail -20 /tmp/said
  } | msmtp "$@" -- $(printf %s "$ERROR_EMAILS_TO" | tr ',' ' ')
}

nightly() {
  touch /tmp/started
  while :; do
    # Seconds until BACKUP_AT (UTC), today or tomorrow
    sleep $((($(date -u -d "$BACKUP_AT" +%s) - $(date -u +%s) + 86400) % 86400 + 1))
    if "$0" now > /tmp/said 2>&1; then cat /tmp/said; else cat /tmp/said >&2; tell || true; fi
  done
}

wanted=${1:-nightly}
if [ $# -gt 0 ]; then shift; fi
case "$wanted" in
  now | check | list | nightly) "$wanted" "$@" ;;
  restore) restore "${1:?which one? See: backup list}" ;;
  *) sed -n '4,8p' "$0"; exit 1 ;;
esac
