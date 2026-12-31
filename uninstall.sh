#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=scripts/lib.sh
source "$ROOT/scripts/lib.sh"
DRY_RUN=false

case "${1:-}" in
    "") ;;
    --dry-run) DRY_RUN=true ;;
    -h|--help)
        printf '%s\n' 'Usage: ./uninstall.sh [--dry-run]'
        exit 0 ;;
    *) die "unknown option: $1" ;;
esac

reset_loaded_keys() {
    local root=$1 file=$2 section="" line
    while IFS= read -r line; do
        case "$line" in
            "[/]") section="" ;;
            "["*"]") section=${line#[}; section=/${section%]} ;;
            *=*) dconf reset "$root$section/${line%%=*}" ;;
        esac
    done < "$file"
}

[[ -f $STATE_ROOT/current-backup ]] || die "no installation rollback snapshot found"
BACKUP_DIR=$(cat "$STATE_ROOT/current-backup")
[[ -d $BACKUP_DIR ]] || die "rollback directory is missing: $BACKUP_DIR"

info "Stopping Hacker Red services"
for unit in hacker-widgets.service hacker-conky.service hidamari-clickthrough.service red-icon-overlay.path red-icon-overlay.timer red-icon-overlay.service; do
    if $DRY_RUN; then
        printf '  [dry-run] systemctl --user disable --now %s\n' "$unit"
    else
        systemctl --user disable --now "$unit" >/dev/null 2>&1 || true
    fi
done

generator="$HOME/.local/bin/hacker-red-icon-overlay"
if grep -qs -- '--restore-launchers' "$generator"; then
    info "Restoring application launchers"
    run python3 "$generator" --restore-launchers
fi

info "Restoring files from $BACKUP_DIR"
if [[ -f $BACKUP_DIR/metadata.tsv ]]; then
    while IFS=$'\t' read -r label target previous; do
        [[ -n $label && -n $target ]] || continue
        remove_target "$target"
        if [[ $previous == present ]]; then
            run install -d "$(dirname "$target")"
            run cp -a "$BACKUP_DIR/files/$label" "$target"
            ok "restored $target"
        else
            ok "removed $target"
        fi
    done < "$BACKUP_DIR/metadata.tsv"
fi

info "Restoring Cinnamon and Nemo settings"
if $DRY_RUN; then
    printf '  [dry-run] restore dconf snapshots\n'
else
    # Loading a snapshot cannot clear keys that were unset before the install,
    # so reset exactly the keys the installer writes first.
    if [[ -f $BACKUP_DIR/cinnamon.dconf ]]; then
        reset_loaded_keys /org/cinnamon "$ROOT/settings/cinnamon.dconf"
        dconf reset /org/cinnamon/desktop/keybindings/custom-list
        for id in {900..906}; do
            dconf reset -f "/org/cinnamon/desktop/keybindings/custom-keybindings/custom$id/"
        done
    fi
    [[ -f $BACKUP_DIR/nemo.dconf ]] && reset_loaded_keys /org/nemo "$ROOT/settings/nemo.dconf"
    if [[ -f $BACKUP_DIR/gnome.dconf ]]; then
        for key in color-scheme gtk-theme icon-theme cursor-theme font-name \
            document-font-name monospace-font-name; do
            dconf reset "/org/gnome/desktop/interface/$key"
        done
    fi
    [[ -f $BACKUP_DIR/cinnamon.dconf ]] && dconf load /org/cinnamon/ < "$BACKUP_DIR/cinnamon.dconf"
    [[ -f $BACKUP_DIR/nemo.dconf ]] && dconf load /org/nemo/ < "$BACKUP_DIR/nemo.dconf"
    [[ -f $BACKUP_DIR/gnome.dconf ]] && dconf load /org/gnome/ < "$BACKUP_DIR/gnome.dconf"
    [[ -f $BACKUP_DIR/plank.dconf ]] && dconf load /net/launchpad/plank/ < "$BACKUP_DIR/plank.dconf"
    [[ -f $BACKUP_DIR/ibus.dconf ]] && dconf load /desktop/ibus/ < "$BACKUP_DIR/ibus.dconf"
    systemctl --user daemon-reload
    unlink "$STATE_ROOT/current-backup"
fi

ok "Previous desktop configuration restored"
printf 'Backup retained at %s\n' "$BACKUP_DIR"
