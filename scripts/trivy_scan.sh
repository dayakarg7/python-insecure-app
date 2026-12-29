#!/usr/bin/env sh

set -eu

: "${1:?Missing IMAGE}"
TAG="${2:?Missing TAG}"

if ! (
  LC_ALL=C
  case "$TAG" in
    [!a-zA-Z0-9_]*|*[!a-zA-Z0-9_.-]*) exit 1 ;;
  esac
  [ "${#TAG}" -le 128 ]
); then
  printf '%s\n' 'Error: TAG must be a valid Docker tag' >&2
  exit 1
fi

GREEN="\033[1;32m"
YELLOW="\033[1;33m"
RESET="\033[0m"

section() {
  echo
  echo "========================================"
  echo "$1"
  echo "========================================"
}

run() {
  printf '\n%b%s%b\n' "$GREEN" "$1" "$RESET"
  shift
  printf '%b%s%b\n' "$YELLOW" "$*" "$RESET"
  echo "========================================"

  "$@"
}

section "Run Trivy vulnerability assessment"

run "Clean scan cache" \
  trivy clean --scan-cache

run "Scan Dockerfile misconfigurations" \
  trivy config \
  --misconfig-scanners dockerfile \
  --format template \
  --template @contrib/html.tpl \
  --output "/tmp/.trivy/report-config-${TAG}.html" \
  /tmp/app

run "Generate vulnerability report (JSON)" \
  trivy sbom \
  --skip-db-update \
  --offline-scan \
  --exit-code 0 \
  --format json \
  --output "/tmp/.trivy/report-${TAG}.json" \
  --scanners vuln \
  --ignorefile /tmp/app/.trivyignore \
  "/tmp/app/.sboms/sbom_${TAG}.json"

run "Generate vulnerability report (HTML)" \
  trivy sbom \
  --skip-db-update \
  --offline-scan \
  --exit-code 0 \
  --format template \
  --template @contrib/html.tpl \
  --output "/tmp/.trivy/report-${TAG}.html" \
  --scanners vuln \
  --ignorefile /tmp/app/.trivyignore \
  "/tmp/app/.sboms/sbom_${TAG}.json"

run "Fail pipeline if fixable vulnerabilities are found" \
  trivy sbom \
  --skip-db-update \
  --offline-scan \
  --exit-code 1 \
  --ignore-unfixed \
  --scanners vuln \
  --ignorefile /tmp/app/.trivyignore \
  "/tmp/app/.sboms/sbom_${TAG}.json"
