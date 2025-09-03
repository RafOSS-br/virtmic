#!/usr/bin/env bash
# virtmic setup/upgrade utility
# Supports: install | upgrade | update-profiles | reinstall | uninstall | status
# - install: first-time install (deps, app, profiles, service enable/start)
# - upgrade: stop service, update app + (optional) profiles, enable/start
# - update-profiles: update ONLY profiles.json (system + optional user copy), hot-reload
# - reinstall: same as install but forces overwrite
# - uninstall: remove app, unit, profiles (keeps user config), disable/stop
# - status: show service status/paths

set -euo pipefail

APP_NAME="virtmic"
APP_DST="/opt/${APP_NAME}"
APP_BIN="${APP_DST}/${APP_NAME}.py"
BIN_LINK="/usr/local/bin/${APP_NAME}"
SYSD_USER_DIR="${HOME}/.config/systemd/user"
UNIT_NAME="${APP_NAME}.service"
UNIT_PATH="${SYSD_USER_DIR}/${UNIT_NAME}"
SYS_PROFILES_DIR="/etc/${APP_NAME}"
SYS_PROFILES="${SYS_PROFILES_DIR}/profiles.json"
USER_CFG_DIR="${HOME}/.config/${APP_NAME}"
USER_PROFILES="${USER_CFG_DIR}/profiles.json"
SRC_PROFILES_DEFAULT="profiles.default.json"
SRC_APP="virtmic.py"
SRC_UNIT="virtmic.service"

ACTION="${1:-}"
WITH_PROFILES="${WITH_PROFILES:-yes}"   # set WITH_PROFILES=no to skip system profiles on upgrade

# ---------- UI ----------
c_green() { printf "\033[32m%s\033[0m\n" "$*"; }
c_yellow(){ printf "\033[33m%s\033[0m\n" "$*"; }
c_red()   { printf "\033[31m%s\033[0m\n" "$*"; }
c_blue()  { printf "\033[36m%s\033[0m\n" "$*"; }
die(){ c_red "Error: $*"; exit 1; }

usage() {
  cat <<EOF
Usage: $0 <command> [options]

Commands:
  install            Fresh install (deps, app, profiles, service enable/start)
  upgrade            Update app; update profiles if WITH_PROFILES=yes (default)
  update-profiles    Update only profiles (system + optional user copy)
  reinstall          Force complete reinstall (overwrite)
  uninstall          Remove app/service/profiles from system (keeps ~/.config/virtmic)
  status             Show service status and paths

Options via env:
  WITH_PROFILES=yes|no   (for 'upgrade')  default: yes

Examples:
  $0 install
  WITH_PROFILES=no $0 upgrade
  $0 update-profiles
EOF
}

require_file() { [[ -f "$1" ]] || die "File not found: $1"; }

pm_detect() {
  if command -v apt >/dev/null 2>&1; then echo apt
  elif command -v dnf >/dev/null 2>&1; then echo dnf
  elif command -v pacman >/dev/null 2>&1; then echo pacman
  else echo none
  fi
}

install_deps() {
  c_blue "[1/6] Installing dependencies (may require sudo)"
  local pm; pm="$(pm_detect)"
  case "$pm" in
    apt)
      sudo apt update
      sudo apt install -y \
        python3 python3-gi python3-pip \
        gstreamer1.0-tools gstreamer1.0-plugins-base \
        gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
        pulseaudio-utils || true
      ;;
    dnf)
      sudo dnf install -y \
        python3 python3-gobject \
        gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad-free \
        pulseaudio-utils || true
      ;;
    pacman)
      sudo pacman -Sy --noconfirm \
        python python-gobject \
        gst-plugins-base gst-plugins-good gst-plugins-bad \
        pulseaudio || true
      ;;
    *)
      c_yellow "Package manager not detected. Please manually install: python3, gstreamer (tools/base/good/bad), pulseaudio-utils."
      ;;
  esac
}

stop_service() {
  c_blue "[*] Stopping service (if active)"
  systemctl --user stop "${UNIT_NAME}" >/dev/null 2>&1 || true
}

start_service() {
  c_blue "[*] Starting service"
  systemctl --user start "${UNIT_NAME}" || true
}

enable_service() {
  c_blue "[*] Enabling service at login (enable)"
  systemctl --user enable "${UNIT_NAME}" || true
}

daemon_reload() {
  systemctl --user daemon-reload || true
}

install_app() {
  c_blue "[2/6] Installing app to ${APP_DST} and link at ${BIN_LINK}"
  require_file "${SRC_APP}"
  sudo mkdir -p "${APP_DST}"
  sudo cp -f "${SRC_APP}" "${APP_BIN}"
  sudo chmod +x "${APP_BIN}"
  sudo ln -sf "${APP_BIN}" "${BIN_LINK}"
}

install_profiles_system() {
  c_blue "[3/6] Installing system profiles at ${SYS_PROFILES}"
  require_file "${SRC_PROFILES_DEFAULT}"
  sudo mkdir -p "${SYS_PROFILES_DIR}"
  if [[ -f "${SYS_PROFILES}" ]]; then
    sudo cp -f "${SYS_PROFILES}" "${SYS_PROFILES}.bak"
  fi
  sudo cp -f "${SRC_PROFILES_DEFAULT}" "${SYS_PROFILES}"
}

install_profiles_user_copy() {
  c_blue "[4/6] Creating user override (if not exists) at ${USER_PROFILES}"
  mkdir -p "${USER_CFG_DIR}"
  if [[ ! -f "${USER_PROFILES}" ]]; then
    cp -n "${SRC_PROFILES_DEFAULT}" "${USER_PROFILES}" || true
  fi
}

install_unit() {
  c_blue "[5/6] Installing user systemd unit"
  require_file "${SRC_UNIT}"
  mkdir -p "${SYSD_USER_DIR}"
  cp -f "${SRC_UNIT}" "${UNIT_PATH}"
  daemon_reload
  enable_service
}

finish_msg() {
  c_green "[6/6] OK"
  echo "Binary: ${BIN_LINK}"
  echo "App dir: ${APP_DST}"
  echo "Unit:    ${UNIT_PATH}"
  echo "Profiles (system): ${SYS_PROFILES} (backup: ${SYS_PROFILES}.bak, if created)"
  echo "Profiles (user):   ${USER_PROFILES} (optional override)"
  echo
  echo "Useful commands:"
  echo "  virtmic                     # opens the TUI"
  echo "  systemctl --user status ${UNIT_NAME}"
  echo "  systemctl --user reload ${UNIT_NAME}  # force hot-reload"
}

cmd_install() {
  install_deps
  install_app
  install_profiles_system
  install_profiles_user_copy
  install_unit
  start_service
  finish_msg
}

cmd_reinstall() {
  stop_service
  install_deps
  install_app
  install_profiles_system
  install_profiles_user_copy
  install_unit
  start_service
  finish_msg
}

cmd_upgrade() {
  c_blue "[Upgrade] Updating app${WITH_PROFILES:+ and profiles (${WITH_PROFILES})}"
  stop_service
  install_app
  if [[ "${WITH_PROFILES}" == "yes" ]]; then
    install_profiles_system
    # do not overwrite user override; only create if not exists
    install_profiles_user_copy
  fi
  install_unit
  start_service
  c_green "Upgrade completed."
}

cmd_update_profiles() {
  c_blue "[Update] Updating only profiles"
  install_profiles_system
  # Do not overwrite user override if already exists
  mkdir -p "${USER_CFG_DIR}"
  if [[ ! -f "${USER_PROFILES}" ]]; then
    cp -n "${SRC_PROFILES_DEFAULT}" "${USER_PROFILES}" || true
    c_green "User profiles copy created at ${USER_PROFILES} (user override)."
  fi
  # Hot-reload: editing profiles is detected automatically; optionally:
  systemctl --user reload "${UNIT_NAME}" >/dev/null 2>&1 || true
  c_green "Profiles updated."
}

cmd_uninstall() {
  c_blue "[Uninstall] Removing service and app"
  stop_service
  systemctl --user disable "${UNIT_NAME}" >/dev/null 2>&1 || true
  rm -f "${UNIT_PATH}" || true
  daemon_reload
  sudo rm -f "${BIN_LINK}" || true
  sudo rm -rf "${APP_DST}" || true
  # System profiles
  if [[ -f "${SYS_PROFILES}" ]]; then
    sudo rm -f "${SYS_PROFILES}" || true
  fi
  # Keep ~/.config/virtmic (user config) for safety
  c_green "Uninstall completed. User configs kept at ${USER_CFG_DIR}."
}

cmd_status() {
  echo "== Status ${APP_NAME} =="
  echo "Binary: ${BIN_LINK} $( [[ -x ${BIN_LINK} ]] && echo '[OK]' || echo '[MISSING]' )"
  echo "App dir: ${APP_DST} $( [[ -d ${APP_DST} ]] && echo '[OK]' || echo '[MISSING]' )"
  echo "System profiles: ${SYS_PROFILES} $( [[ -f ${SYS_PROFILES} ]] && echo '[OK]' || echo '[MISSING]' )"
  echo "User profiles:   ${USER_PROFILES} $( [[ -f ${USER_PROFILES} ]] && echo '[OK]' || echo '[MISSING]' )"
  echo "Unit:            ${UNIT_PATH} $( [[ -f ${UNIT_PATH} ]] && echo '[OK]' || echo '[MISSING]' )"
  echo
  systemctl --user status "${UNIT_NAME}" --no-pager || true
}

# ---------- Main ----------
case "${ACTION}" in
  install)          cmd_install ;;
  reinstall)        cmd_reinstall ;;
  upgrade)          cmd_upgrade ;;
  update-profiles)  cmd_update_profiles ;;
  uninstall)        cmd_uninstall ;;
  status)           cmd_status ;;
  ""|help|-h|--help) usage ;;
  *)
    usage
    die "Invalid command: ${ACTION}"
    ;;
esac

