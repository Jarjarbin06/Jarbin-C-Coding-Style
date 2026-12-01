#!/bin/sh
# ============================================================
# Install (or remove) the jccs launcher.
# ============================================================
# Usage:
#   bin/install-launcher.sh install <jccs-home> <bin-directory>
#   bin/install-launcher.sh uninstall <bin-directory>
#
# The installed launcher is bin/jccs with JCCS_HOME set to
# <jccs-home>, so it works from any directory (/usr/bin,
# /usr/local/bin, ~/.local/bin...).
# ============================================================

set -eu

# Name of the installed command.
COMMAND=jccs

usage() {
    printf 'usage: %s install <jccs-home> <bin-directory> | uninstall <bin-directory>\n' "$0" >&2
    exit 2
}

action=${1:-}
case "$action" in
    install)
        [ "$#" -eq 3 ] || usage
        home=$(CDPATH= cd -- "$2" && pwd -P)
        directory=$3
        source_file="$home/bin/jccs"
        [ -f "$source_file" ] || { printf 'error: %s not found\n' "$source_file" >&2; exit 4; }
        case "$home" in
            *"
"*) printf 'error: the installation path contains a newline\n' >&2; exit 4 ;;
        esac
        mkdir -p -- "$directory"
        target="$directory/$COMMAND"
        temporary=$(mktemp "$directory/.$COMMAND.XXXXXX")
        trap 'rm -f -- "$temporary"' EXIT INT TERM
        # Escape the path for a single-quoted shell string, then for sed.
        quoted=$(printf '%s' "$home" | sed "s/'/'\\\\''/g")
        replacement=$(printf '%s' "$quoted" | sed 's/[\\&|]/\\&/g')
        sed "s|^JCCS_HOME='@JCCS_HOME@'\$|JCCS_HOME='$replacement'|" "$source_file" > "$temporary"
        grep -q '^JCCS_HOME=.@JCCS_HOME@.$' "$temporary" && { printf 'error: could not configure the launcher\n' >&2; exit 1; }
        chmod 755 "$temporary"
        mv -f -- "$temporary" "$target"
        trap - EXIT INT TERM
        printf '%s\n' "$target"
        case ":${PATH}:" in
            *":$directory:"*) ;;
            *) printf 'warning: %s is not in your PATH\n' "$directory" >&2 ;;
        esac
        ;;
    uninstall)
        [ "$#" -eq 2 ] || usage
        target="$2/$COMMAND"
        if [ -f "$target" ] && grep -q 'launcher of Jarbin-C-Coding-Style' "$target"; then
            rm -f -- "$target"
            printf 'removed %s\n' "$target"
        elif [ -e "$target" ]; then
            printf 'error: %s is not a jccs launcher, left untouched\n' "$target" >&2
            exit 4
        fi
        ;;
    *)
        usage
        ;;
esac
