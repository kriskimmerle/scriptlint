#!/usr/bin/env bash
set -euo pipefail

# A well-structured script with error handling and help

usage() {
    echo "Usage: $(basename "$0") [OPTIONS]"
    echo ""
    echo "Options:"
    echo "  -h, --help    Show this help"
    echo "  -v, --verbose Enable verbose output"
}

main() {
    local verbose=false

    while [[ $# -gt 0 ]]; do
        case "$1" in
            -h|--help) usage; exit 0 ;;
            -v|--verbose) verbose=true; shift ;;
            *) echo "Unknown option: $1"; usage; exit 1 ;;
        esac
    done

    echo "Running with verbose=$verbose"
}

main "$@"
