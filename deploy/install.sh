#!/usr/bin/env bash
# Install or update UMB on Debian 13, on a host set up by voice-apps. voice-apps runs it, from
# Voice Apps Administration (Software Upgrades > Install/Upgrade) or its command voice-apps-install
# (docs/setup.md, "Install"). By hand, for development, as root, from a copy of the repository:
#
#   bash deploy/install.sh [--dry-run] [--host svc.example.net] [--repo URL]
#
# voice-apps comes first, at level 8 or later (its docs/setup.md, "Install"): it installs every
# Debian package UMB needs (Python, git, Apache...), Apache's modules, the host's two sites, CUCM's
# images, and the host's login page, https://<host>/, which every application shares. This script checks it
# (voice-apps-update --require) and installs no package itself, then adds only UMB's own pieces: its
# system user, its code and service, its bootstrap file, its two Apache snippets in the folders of
# voice-apps' sites, and its product file (UMB then uses the shared login, and "Navigation" lists it).
#
# Nothing is asked about this host, and no secret file is needed: its name (voice-apps-update --host;
# another one: --host), the login, the administrators, CUCM's settings and the time zone are voice-apps'.
#
# It copies its own copy of the repository to /opt/voice-umb/src; run alone, without one, it clones --repo
# there, or updates that clone. Each time:
#   - the host's name is checked before anything is changed: once installed, it is the one of
#     /etc/voice-umb/config.toml (web.admin_base_url; another --host is refused);
#   - /etc/voice-umb/config.toml is left as it is;
#   - the systemd unit is replaced by UMB's (the one it replaces is kept as voice-umb.service.old;
#     local changes go in "systemctl edit voice-umb");
#   - an Apache snippet or the product file that differs from UMB's is shown, and replaced (kept as
#     .bak) unless you say no: the shared login needs them;
#   - voice-umb is restarted, apache2 only if UMB's snippets or www-data's groups changed;
#   - "voice-umb check" tells, at the end, whether the shared login answers.
#
# --dry-run: says what each step would do, changes nothing (it may be run as any user).

set -euo pipefail

REPO_URL="https://github.com/darkponay/voice-umb.git"
PREFIX=/opt/voice-umb
SRC=$PREFIX/src
VENV=$PREFIX/venv
STATE=/var/lib/voice-umb
ETC=/etc/voice-umb
CONFIG=$ETC/config.toml
UNIT=/etc/systemd/system/voice-umb.service
SOCKET=/run/voice-umb/http.sock
APACHE=/etc/apache2
# voice-apps, the host's foundation, and the level of it UMB relies on (voice-apps'
# docs/developers/contract.md, "Levels"): level 8, the pages' kit (its library draws UMB's pages, with
# the images of CUCM they use), the shared login (level 6), every Debian package UMB needs (level 3:
# git, to clone it, included) and UMB's preset (its name and its address).
VOICE_APPS=/usr/local/sbin/voice-apps-update
VOICE_APPS_LEVEL=8
VOICE_APPS_CLIENT=/opt/voice-apps/src/client   # the library, installed in UMB's own environment
APPS=/etc/voice-apps.d
PRODUCT=$APPS/voice-umb.toml             # UMB's product file: the shared login and its menu
SITE=""                                  # voice-apps' sites: $SITE (80) and $SITE-ssl (443), as
                                         # voice-apps-update --site names them; set by voice_apps()
APPS_HOST=""                             # the host's name, as voice-apps has it (--host)
EXAMPLE_HOST_RE='svc\.example\.net'      # the host name written in deploy/apache/*.conf
EXAMPLE_SITE_RE='\bsvc\b'                # and its sites' name, there too (svc.d/, svc-ssl.d/...)

DRY_RUN=0
HOST=""
CHECK_PAUSE=2                            # seconds between two tries of check_login

say() { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

usage() {
    sed -n '2,/^$/s/^# \{0,1\}//p' "$0"   # the comment above, up to its first blank line
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        --host) [ $# -ge 2 ] || die "--host needs a host name"; HOST=$2; shift ;;
        --host=*) HOST=${1#--host=} ;;
        --repo) [ $# -ge 2 ] || die "--repo needs a URL"; REPO_URL=$2; shift ;;
        --repo=*) REPO_URL=${1#--repo=} ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown option: $1 (see --help)" ;;
    esac
    shift
done

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# A command that changes the system: with --dry-run, only printed.
run() {
    if [ "$DRY_RUN" = 1 ]; then
        printf '    would run:'
        printf ' %q' "$@"
        printf '\n'
    else
        "$@"
    fi
}

# ask QUESTION DEFAULT (y or n): true for yes. Without a terminal, or with --dry-run: the default.
ask() {
    local question=$1 default=$2 answer hint=y/N
    [ "$default" = y ] && hint=Y/n
    if [ "$DRY_RUN" = 1 ] || [ ! -t 0 ]; then
        note "$question [$hint] -> $default (the default: no terminal, or --dry-run)"
        [ "$default" = y ]
        return
    fi
    read -r -p "$question [$hint] " answer || answer=""
    case "${answer:-$default}" in
        [yYoO]*) return 0 ;;
        *) return 1 ;;
    esac
}

lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

valid_host() {  # an ASCII host name with at least one dot (the names browsers and the services use)
    [[ $1 =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$ ]]
}

valid_site() {  # the name of voice-apps' sites (the host's first label)
    [[ $1 =~ ^[a-z0-9][a-z0-9-]*$ ]]
}

# ----- 1. the system, voice-apps and the host's name ----------------------------------

check_system() {
    say "Checking the system"
    if [ "$DRY_RUN" = 1 ]; then
        note "dry run: nothing is changed; each step says what it would do"
    elif [ "$(id -u)" != 0 ]; then
        die "run as root (su - or sudo -i first, then bash $0), or with --dry-run to see the steps"
    fi
    local id="" version=""
    if [ -r /etc/os-release ]; then
        id=$(. /etc/os-release && printf '%s' "${ID:-}")
        version=$(. /etc/os-release && printf '%s' "${VERSION_ID:-}")
    fi
    if [ "$id" = debian ] && [ "$version" = 13 ]; then
        note "Debian 13"
    else
        warn "this script is written for Debian 13, not ${id:-an unknown system} ${version}"
        if [ "$DRY_RUN" = 0 ]; then
            ask "Continue anyway?" n || die "this server is not Debian 13"
        fi
    fi
    if [ ! -d /run/systemd/system ]; then
        [ "$DRY_RUN" = 1 ] || die "systemd is not running here: UMB runs as a systemd service"
        warn "systemd is not running here"
    fi
}

# voice-apps: installed first, at the level UMB relies on (every Debian package it needs: git,
# Python 3.11 or later and its venv module, Apache with its modules; the host's two sites with their
# .d folders, CUCM's images). Without it, or at a lower level, nothing is changed. The name of its
# sites, where UMB's snippets go, is the one it gives (never worked out here), and so is its
# host's name.
voice_apps() {
    say "voice-apps, the host's foundation (Debian packages, Apache and its sites, CUCM's images): level $VOICE_APPS_LEVEL or later"
    local version needed="install or upgrade voice-apps to level $VOICE_APPS_LEVEL (its docs/setup.md, \"Install\", \"Upgrade\")"
    if [ ! -x "$VOICE_APPS" ]; then
        [ "$DRY_RUN" = 1 ] || die "voice-apps is not installed: $needed"
        warn "$VOICE_APPS is not there: $needed"
        note "without --dry-run: it stops here"
        return
    fi
    version=$("$VOICE_APPS" --version 2>/dev/null | head -n 1 || true)
    if "$VOICE_APPS" --require "$VOICE_APPS_LEVEL" >/dev/null 2>&1; then
        note "${version:-voice-apps}: installed"
    else
        [ "$DRY_RUN" = 1 ] || die "UMB needs voice-apps level $VOICE_APPS_LEVEL or later, not ${version:-an older one}: $needed"
        warn "UMB needs voice-apps level $VOICE_APPS_LEVEL or later, not ${version:-an older one}: $needed"
        note "without --dry-run: it stops here"
    fi
    SITE=$("$VOICE_APPS" --site 2>/dev/null || true)
    APPS_HOST=$(lower "$("$VOICE_APPS" --host 2>/dev/null || true)")
    if ! valid_site "$SITE"; then
        [ "$DRY_RUN" = 1 ] || die "voice-apps-update --site names no site ('$SITE'): check voice-apps' install"
        warn "voice-apps-update --site names no site ('$SITE')"
        SITE=""
        return
    fi
    note "its sites: $SITE (port 80) and $SITE-ssl (port 443), for ${APPS_HOST:-its host}"
}

# The host's name, before anything is changed (the bootstrap file and Apache's snippets are written
# for it), never asked: once installed, the one of the bootstrap file's web.admin_base_url (another
# --host is refused); else --host, else voice-apps' host. Always in lower case.
find_host() {
    say "The host's name"
    local found=""
    HOST=$(lower "$HOST")
    if [ -e "$CONFIG" ]; then
        if [ -r "$CONFIG" ]; then
            found=$(sed -n 's|^[[:space:]]*admin_base_url[[:space:]]*=[[:space:]]*"https://\([^/:"]*\).*|\1|p' "$CONFIG" |
                    head -n 1 || true)
            found=$(lower "$found")
        else
            note "$CONFIG cannot be read by this user: the host it names is not known here"
        fi
    fi
    if [ -n "$found" ]; then
        if [ -n "$HOST" ] && [ "$HOST" != "$found" ]; then
            die "UMB is installed for $found (web.admin_base_url in $CONFIG), not $HOST: to move it, edit web.admin_base_url there first"
        fi
        HOST=$found
        note "$HOST (web.admin_base_url in $CONFIG)"
    else
        HOST=${HOST:-$APPS_HOST}
        [ -n "$HOST" ] ||
            die "no host name: voice-apps-update --host gives none; give one with --host, e.g. --host svc.example.net"
    fi
    valid_host "$HOST" || die "not a full host name: '$HOST' (give one with --host, e.g. --host svc.example.net)"
    if [ -z "$SITE" ]; then
        SITE=${HOST%%.*}
        note "voice-apps' sites taken as $SITE and $SITE-ssl (the host's first label) for this dry run"
    fi
    if [ -n "$APPS_HOST" ] && [ "$HOST" != "$APPS_HOST" ]; then
        warn "voice-apps' sites $SITE and $SITE-ssl are for $APPS_HOST, UMB's addresses for $HOST: a ServerAlias of theirs must name $HOST"
    fi
    note "UMB's addresses: http://$HOST/umb/hook/<service> and http://$HOST/umb/cuni (Stalwart, Unity Connection),"
    note "https://$HOST/umb/ (the config page; http://$HOST/umb/ redirects there)"
}

# ----- 2. where the code comes from -------------------------------------------

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CHECKOUT=$(cd "$HERE/.." && pwd)
FROM=clone      # copy: from the repository this script is in; clone: git clone/pull into $SRC
CODE=$SRC       # where the files below are read from (config.example.toml, deploy/...)

find_code() {
    if [ -f "$CHECKOUT/pyproject.toml" ] && grep -q '^name = "voice-umb"' "$CHECKOUT/pyproject.toml"; then
        FROM=copy
        CODE=$CHECKOUT
    elif [ -z "$REPO_URL" ]; then
        die "no repository to clone: run this script from a clone of the repository, or give --repo URL"
    fi
}

system_user() {
    say "The voice-umb system user"
    if getent passwd voice-umb >/dev/null 2>&1; then
        note "voice-umb exists"
    else
        run useradd --system --user-group --home-dir "$STATE" --no-create-home --shell /usr/sbin/nologin voice-umb
    fi
}

copy_code() {
    say "The code: $SRC"
    if [ "$FROM" = clone ]; then
        if [ -d "$SRC/.git" ]; then
            run git -C "$SRC" pull --ff-only
        elif [ -e "$SRC" ]; then
            [ "$DRY_RUN" = 1 ] || die "$SRC is there but is not a git clone: run $SRC/deploy/install.sh instead"
            warn "$SRC is there but is not a git clone"
            note "without --dry-run: it stops here (run $SRC/deploy/install.sh instead)"
        else
            run install -d -m 755 "$PREFIX"
            run git clone "$REPO_URL" "$SRC"
        fi
        return
    fi
    if [ "$CHECKOUT" -ef "$SRC" ]; then   # the same folder, however its path is written
        note "running from $SRC: the code is already there"
        return
    fi
    if [ -d "$SRC/.git" ]; then
        warn "$SRC is a git clone (an earlier install)"
        if [ "$DRY_RUN" = 1 ]; then
            note "without --dry-run: asks whether to replace it with a copy of $CHECKOUT (no: it stops here)"
        else
            ask "Replace it with a copy of $CHECKOUT?" n ||
                die "stopped: update that clone (git -C $SRC pull --ff-only) and run $SRC/deploy/install.sh"
        fi
    fi
    note "copied from $CHECKOUT (without .git, .venv, build files), owned by root"
    run install -d -m 755 "$PREFIX"
    run rm -rf "$SRC.new"
    run install -d -m 755 "$SRC.new"
    if [ "$DRY_RUN" = 1 ]; then
        note "would copy $CHECKOUT to $SRC.new with tar"
    else
        # Never the local configuration or data a test checkout may hold (.gitignore): a
        # config.toml, secrets/, a voice-umb.db (its secret table holds passwords and keys); and,
        # while its files are in the repository, the Docker bridge's .env, data/ and *.sqlite3.
        tar -C "$CHECKOUT" --exclude=.git --exclude=.venv --exclude=__pycache__ --exclude='*.egg-info' \
            --exclude=./build --exclude=./dist --exclude=./config.toml --exclude=./secrets \
            --exclude='*.db' --exclude='*.db-wal' --exclude='*.db-shm' --exclude='*.db.bak*' \
            --exclude=./.env --exclude=./data --exclude='*.sqlite3*' \
            --exclude=.pytest_cache -cf - . | tar -C "$SRC.new" --no-same-owner -xf -
    fi
    run chmod -R u=rwX,go=rX "$SRC.new"
    if [ -e "$SRC" ]; then
        run rm -rf "$SRC.old"
        run mv "$SRC" "$SRC.old"
    fi
    run mv "$SRC.new" "$SRC"
    run rm -rf "$SRC.old"
}

python_env() {
    say "The Python environment: $VENV"
    [ -x "$VENV/bin/python" ] || run python3 -m venv "$VENV"
    # pip builds in $SRC: run from there again (a git clone, updated), setuptools reuses its build/ and
    # never removes a file from it, so a module deleted upstream would stay in the wheel.
    run rm -rf "$SRC/build" "$VOICE_APPS_CLIENT/build"
    # voice-apps' library first, from its folder: it is on no package index.
    run "$VENV/bin/pip" install --quiet --disable-pip-version-check --upgrade "$VOICE_APPS_CLIENT"
    run "$VENV/bin/pip" install --quiet --disable-pip-version-check --upgrade "$SRC"
    run ln -sfn "$VENV/bin/voice-umb" /usr/local/bin/voice-umb
    note "the command line: sudo -u voice-umb voice-umb ... (as the voice-umb user)"
}

# ----- 3. the database and the bootstrap file ---------------------------------

state_dir() {
    say "The database folder: $STATE (0700, voice-umb)"
    run install -d -m 700 -o voice-umb -g voice-umb "$STATE"
}

# The host, $HOST, is find_host()'s: checked before anything was changed.
bootstrap_file() {
    say "The bootstrap file: $CONFIG"
    run install -d -m 755 "$ETC"
    if [ -e "$CONFIG" ]; then
        note "already there: kept (never overwritten)"
        return
    fi
    if [ ! -f "$CODE/config.example.toml" ]; then
        note "would write it from $CODE/config.example.toml (not there yet: the code is cloned first)"
        return
    fi
    {
        printf '# Written by deploy/install.sh on %s for %s.\n' "$(date +%Y-%m-%d)" "$HOST"
        sed "s/svc\.example\.net/$HOST/g" "$CODE/config.example.toml"
    } > "$TMP/config.toml"
    note "the database, the socket, and the config page's address: https://$HOST/umb"
    note "(the login, CUCM's settings and the time zone are voice-apps')"
    run install -m 640 -o root -g voice-umb "$TMP/config.toml" "$CONFIG"
}

# ----- 4. the service -----------------------------------------------------------

service() {
    say "The systemd unit: $UNIT"
    local unit=$CODE/deploy/systemd/voice-umb.service
    if [ ! -f "$unit" ]; then
        note "would install $unit (not there yet: the code is cloned first)"
    elif [ -f "$UNIT" ] && cmp -s "$unit" "$UNIT"; then
        note "unchanged"
    else
        if [ -f "$UNIT" ]; then
            note "replaced by UMB's version; the old one is kept as $UNIT.old"
            note "(local changes belong in a drop-in: systemctl edit voice-umb)"
            run cp -p "$UNIT" "$UNIT.old"
        fi
        run install -m 644 "$unit" "$UNIT"
    fi
    run systemctl daemon-reload
    run systemctl enable voice-umb
    run systemctl restart voice-umb
    if [ "$DRY_RUN" = 1 ]; then
        return
    fi
    # Where it listens, as the kept config.toml says (an existing install may use another socket,
    # or TCP: listen_socket = "").
    local i sock
    sock=$(sed -n 's|^[[:space:]]*listen_socket[[:space:]]*=[[:space:]]*"\([^"]*\)".*|\1|p' "$CONFIG" | head -n 1)
    for i in $(seq 1 30); do
        if [ -n "$sock" ]; then
            [ -S "$sock" ] && break
        else
            systemctl is-active --quiet voice-umb && break
        fi
        sleep 0.5
    done
    if { [ -n "$sock" ] && [ ! -S "$sock" ]; } || ! systemctl is-active --quiet voice-umb; then
        journalctl -u voice-umb -n 30 --no-pager || true
        die "UMB did not start (above: its last log lines; systemctl status voice-umb)"
    fi
    note "running, listening on ${sock:-the TCP address of $CONFIG}"
}

# ----- 5. Apache, and the shared login (voice-apps) -----------------------------

PLACED=()         # the files place wrote: "new DEST", or "bak DEST" (DEST.bak: the one it replaced)
CHANGED=0         # place wrote a file
GROUP_CHANGED=0   # www-data joined the voice-umb group

# place REL DEST: deploy/REL, written for $HOST and $SITE, at DEST; a different DEST is replaced unless
# the admin says no: nobody could log in with an older one.
place() {
    local file=$CODE/deploy/$1 dest=$2 new
    new=$TMP/$(basename "$dest")
    if [ ! -f "$file" ]; then
        note "would write $dest (not there yet: the code is cloned first)"
        return
    fi
    # $HOST and $SITE: checked by valid_host and valid_site, safe here. The host is held as a newline
    # (no line has one) while the sites' name is written: the example host holds that name.
    sed -e "s/$EXAMPLE_HOST_RE/\n/g" -e "s/$EXAMPLE_SITE_RE/$SITE/g" -e "s/\n/$HOST/g" "$file" > "$new"
    if [ ! -e "$dest" ]; then
        note "$dest: written"
        run install -m 644 "$new" "$dest"
        PLACED+=("new $dest")
        CHANGED=1
    elif cmp -s "$new" "$dest"; then
        note "$dest: unchanged"
    else
        note "$dest differs from UMB's version:"
        diff -u "$dest" "$new" | sed 's/^/      /' | head -n 80 || true
        if ask "Replace $dest (kept as $dest.bak)?" y; then
            run cp -p "$dest" "$dest.bak"
            run install -m 644 "$new" "$dest"
            PLACED+=("bak $dest")
            CHANGED=1
        else
            warn "$dest: kept as it is; UMB's login may not work with it"
        fi
    fi
}

# take_back: Apache refused what place wrote. Each file it replaced comes back from its .bak; each
# new one is removed.
take_back() {
    local entry dest
    for entry in "${PLACED[@]}"; do
        dest=${entry#* }
        if [ "${entry%% *}" = bak ]; then
            run mv -f "$dest.bak" "$dest"
        else
            run rm -f "$dest"
        fi
        note "$dest: taken back"
    done
    PLACED=()
}

# Only UMB's own pieces: voice-apps enabled the modules and the sites, and made their folders.
apache() {
    say "Apache: UMB's snippets in the folders of voice-apps' sites $SITE (port 80) and $SITE-ssl (port 443)"
    local folder
    for folder in "$APACHE/$SITE.d" "$APACHE/$SITE-ssl.d"; do
        if [ ! -d "$folder" ]; then
            [ "$DRY_RUN" = 1 ] || die "$folder is not there: voice-apps makes it (its deploy/install.sh)"
            warn "$folder is not there (voice-apps makes it): without --dry-run, it stops here"
        fi
    done
    if id -nG www-data 2>/dev/null | tr ' ' '\n' | grep -x voice-umb >/dev/null; then
        note "www-data is in the voice-umb group (it opens the socket)"
    else
        run usermod -aG voice-umb www-data
        GROUP_CHANGED=1
    fi
    # UMB's own snippets only: voice-apps owns Apache, its modules and the host's two sites.
    place apache/voice-umb.conf "$APACHE/$SITE.d/voice-umb.conf"
    place apache/voice-umb-ssl.conf "$APACHE/$SITE-ssl.d/voice-umb-ssl.conf"
    if [ "$CHANGED" = 0 ] && [ "$GROUP_CHANGED" = 0 ]; then
        note "Apache: nothing changed, not restarted"
        return
    fi
    if ! run apache2ctl configtest; then
        # UMB shares this Apache: never leave it a configuration it refuses.
        [ ${#PLACED[@]} -gt 0 ] ||
            die "Apache refuses its configuration (not UMB's snippets: unchanged); Apache was not restarted"
        take_back
        run apache2ctl configtest || true
        die "Apache refused UMB's snippets: they were taken back, Apache was not restarted"
    fi
    run systemctl restart apache2   # a restart, not a reload: www-data's new group
}

# UMB's product file (voice-apps' docs/developers/contract.md, "The product file"; voice-apps has UMB's
# preset: its name, its address) in voice-apps' folder, which UMB never creates; then
# voice-apps-update, which opens the login's private socket to UMB and fetches CUCM's missing images.
shared_login() {
    say "The shared login, https://$HOST/: UMB's product file $PRODUCT"
    place voice-apps/voice-umb.toml "$PRODUCT"
    if ! run "$VOICE_APPS"; then
        warn "voice-apps-update failed (above): nobody may be able to log in to UMB yet; run $VOICE_APPS once fixed"
    fi
}

# ----- 6. the login answers -------------------------------------------------------

# As UMB's own user: voice-apps opens the private socket a few seconds after voice-apps-update.
check_login() {
    say "The shared login, seen from UMB"
    local command=("$VENV/bin/voice-umb" -c "$CONFIG" check) i answer=""
    if [ "$DRY_RUN" = 1 ]; then
        printf '    would run: runuser -u voice-umb --'
        printf ' %q' "${command[@]}"
        printf '\n'
        return
    fi
    for i in $(seq 1 10); do
        if answer=$(cd / && runuser -u voice-umb -- "${command[@]}" 2>&1); then
            note "it answers"
            return
        fi
        sleep "$CHECK_PAUSE"
    done
    printf '%s\n' "$answer" | sed 's/^/    /'
    warn "the shared login does not answer UMB (above): systemctl status voice-apps"
}

main() {
    check_system
    voice_apps
    find_code
    find_host
    system_user
    copy_code
    CODE=$SRC
    [ "$DRY_RUN" = 1 ] && [ "$FROM" = copy ] && CODE=$CHECKOUT   # not copied: read from the checkout
    python_env
    state_dir
    bootstrap_file
    service
    apache
    shared_login
    check_login
    say "Done"
    note "Log in at https://$HOST/ and choose Unified Messaging Bridge in Navigation."
}

main
