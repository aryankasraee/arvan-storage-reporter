#!/bin/sh
# Entry point for the report container.
#
#   docker compose run --rm report --week --html      -> args win
#   docker compose run --rm report                    -> falls back to REPORT_ARGS
#   INTERVAL_SECONDS=86400                            -> repeat forever
set -eu

REPORT_SCRIPT=${REPORT_SCRIPT:-arvan_report.py}
REPORT_ARGS=${REPORT_ARGS:-"--week --html --csv --json"}
INTERVAL_SECONDS=${INTERVAL_SECONDS:-0}

if [ "$#" -gt 0 ]; then
    exec python3 "/app/$REPORT_SCRIPT" "$@"
fi

run_once() {
    # REPORT_ARGS is deliberately unquoted: it carries several flags.
    # shellcheck disable=SC2086
    python3 "/app/$REPORT_SCRIPT" $REPORT_ARGS
}

case "$INTERVAL_SECONDS" in
    '' | *[!0-9]* | 0)
        run_once
        ;;
    *)
        echo "loop mode: every ${INTERVAL_SECONDS}s" >&2
        while true; do
            run_once || echo "report failed, retrying next cycle" >&2
            sleep "$INTERVAL_SECONDS"
        done
        ;;
esac
