#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
virtmic.py
- Virtual microphone (PulseAudio/PipeWire) with voices and hot-reload
- Config in ~/.config/virtmic/config.json
- Profiles in /etc/virtmic/profiles.json (base) and ~/.config/virtmic/profiles.json (override)
- Interactive TUI (curses)
"""

import json, os, sys, signal, subprocess, time, curses
from pathlib import Path
from shutil import which

CONFIG_DIR = Path.home() / ".config" / "virtmic"
CONFIG_PATH = CONFIG_DIR / "config.json"
USER_PROFILES_PATH = CONFIG_DIR / "profiles.json"
SYSTEM_PROFILES_PATH = Path("/etc/virtmic/profiles.json")
RUNTIME_DIR = Path("/run/user") / str(os.getuid()) / "virtmic"
RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

VIRT_SINK_NAME = "virtmic_sink"
VIRT_SINK_DESC = "VirtualMic (sink)"
VIRT_SOURCE_NAME = "virtmic_source"
VIRT_SOURCE_DESC = "VirtualMic (source)"

DEFAULT_CFG = {
    "selected_source": None,
    "category": "Funny",
    "profile": "Squirrel",
    "intensity": 50,           # 0..100
    "volume": 1.0
}

# ====== Utils ======
def which_or_die(binname):
    if not which(binname):
        print(f"Missing dependency: {binname}. Run: sudo ./setup.sh")
        sys.exit(1)

def sh(cmd, check=True):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True, check=check)

def load_config():
    if CONFIG_PATH.exists():
        try:
            return {**DEFAULT_CFG, **json.loads(CONFIG_PATH.read_text(encoding="utf-8"))}
        except Exception:
            pass
    return DEFAULT_CFG.copy()

def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

def _safe_json_load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}

def load_profiles():
    base = _safe_json_load(SYSTEM_PROFILES_PATH) if SYSTEM_PROFILES_PATH.exists() else {}
    if USER_PROFILES_PATH.exists():
        user = _safe_json_load(USER_PROFILES_PATH)
        for cat, profs in (user or {}).items():
            base.setdefault(cat, {})
            base[cat].update(profs or {})
    if not base:
        base = {
            "Funny": {
                "Squirrel": {"pitch_base":1.3,"pitch_range":0.9,"tempo_base":1.05,"tempo_range":0.15,"fx":[]},
                "Helium":  {"pitch_base":1.1,"pitch_range":0.7,"tempo_base":1.00,"tempo_range":0.10,"fx":[]}
            }
        }
    return base

def list_pulse_sources():
    out = sh("pactl list short sources").stdout.strip().splitlines()
    items = []
    for line in out:
        parts = line.split("\t")
        if len(parts) >= 2:
            name = parts[1]
            if not name.endswith(".monitor"):
                items.append(name)
    return items

def module_loaded_by_name(name):
    out = sh("pactl list short modules").stdout
    for line in out.splitlines():
        if name in line:
            return line.split("\t")[0]
    return None

def ensure_virtual_devices():
    if not module_loaded_by_name(f"sink_name={VIRT_SINK_NAME}"):
        sh(f"pactl load-module module-null-sink sink_name={VIRT_SINK_NAME} sink_properties=device.description='{VIRT_SINK_DESC}'")
    if not module_loaded_by_name(f"source_name={VIRT_SOURCE_NAME}"):
        sh(f"pactl load-module module-remap-source master={VIRT_SINK_NAME}.monitor source_name={VIRT_SOURCE_NAME} source_properties=device.description='{VIRT_SOURCE_DESC}'")
    time.sleep(0.25)

def unload_virtual_devices():
    out = sh("pactl list short modules").stdout
    ids = [line.split("\t")[0] for line in out.splitlines()
           if f"sink_name={VIRT_SINK_NAME}" in line or f"source_name={VIRT_SOURCE_NAME}" in line]
    for mid in ids:
        try: sh(f"pactl unload-module {mid}")
        except subprocess.CalledProcessError: pass

def intensity_to_params(voice_profiles, cat, prof, intensity):
    p = voice_profiles[cat][prof]
    m = max(0.0, min(1.0, intensity/100.0))
    pitch = float(p.get("pitch_base",1.0)) + float(p.get("pitch_range",0.0)) * m
    tempo = float(p.get("tempo_base",1.0)) + float(p.get("tempo_range",0.0)) * m
    pitch = max(0.4, min(2.5, pitch))
    tempo = max(0.7, min(1.5, tempo))
    fx = list(p.get("fx", []))
    return pitch, tempo, fx

def build_gst_cmd(voice_profiles, cfg):
    mic = cfg.get("selected_source")
    if not mic:
        raise RuntimeError("No microphone configured.")
    cat = cfg.get("category")
    prof = cfg.get("profile")
    if cat not in voice_profiles:
        cat = list(voice_profiles.keys())[0]
    if prof not in voice_profiles[cat]:
        prof = list(voice_profiles[cat].keys())[0]
    pitch, tempo, fx = intensity_to_params(voice_profiles, cat, prof, int(cfg.get("intensity",50)))
    chain = [
        f"pulsesrc device={mic}",
        "audioconvert",
        "audioresample",
        f"pitch pitch={pitch:.3f} tempo={tempo:.3f}",
    ] + fx + [
        f"volume volume={float(cfg.get('volume',1.0)):.3f}",
        f"pulsesink device={VIRT_SINK_NAME} sync=false"
    ]
    return "gst-launch-1.0 -q " + " ! ".join(chain)

# ====== service with hot-reload (config + profiles.json) ======
_child = None
_last_cfg_snapshot = None
_last_cfg_mtime = 0
_last_sysprof_mtime = 0
_last_userprof_mtime = 0

def start_pipeline():
    global _child
    vp = load_profiles()
    cmd = build_gst_cmd(vp, load_config())
    print(f"[virtmic] pipeline: {cmd}")
    _child = subprocess.Popen(cmd, shell=True, preexec_fn=os.setsid)

def stop_pipeline():
    global _child
    if _child and _child.poll() is None:
        try:
            _child.terminate(); _child.wait(timeout=2)
        except Exception:
            try: _child.kill()
            except Exception: pass
    _child = None

def reload_pipeline():
    stop_pipeline()
    ensure_virtual_devices()
    start_pipeline()

def sig_hup(signum, frame):
    print("[virtmic] SIGHUP -> reload")
    reload_pipeline()

def run_service_loop():
    which_or_die("pactl"); which_or_die("gst-launch-1.0")
    signal.signal(signal.SIGHUP, sig_hup)
    signal.signal(signal.SIGTERM, lambda s,f: (stop_pipeline(), unload_virtual_devices(), sys.exit(0)))
    ensure_virtual_devices()
    start_pipeline()

    global _last_cfg_snapshot, _last_cfg_mtime, _last_sysprof_mtime, _last_userprof_mtime
    _last_cfg_snapshot = json.dumps(load_config(), sort_keys=True)
    _last_cfg_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else 0
    _last_sysprof_mtime = SYSTEM_PROFILES_PATH.stat().st_mtime if SYSTEM_PROFILES_PATH.exists() else 0
    _last_userprof_mtime = USER_PROFILES_PATH.stat().st_mtime if USER_PROFILES_PATH.exists() else 0

    while True:
        time.sleep(0.5)
        changed = False
        if CONFIG_PATH.exists():
            m = CONFIG_PATH.stat().st_mtime
            if m != _last_cfg_mtime:
                _last_cfg_mtime = m
                snap = json.dumps(load_config(), sort_keys=True)
                if snap != _last_cfg_snapshot:
                    _last_cfg_snapshot = snap
                    changed = True
        msys = SYSTEM_PROFILES_PATH.stat().st_mtime if SYSTEM_PROFILES_PATH.exists() else 0
        musr = USER_PROFILES_PATH.stat().st_mtime if USER_PROFILES_PATH.exists() else 0
        if msys != _last_sysprof_mtime or musr != _last_userprof_mtime:
            _last_sysprof_mtime = msys; _last_userprof_mtime = musr
            changed = True
        if changed:
            print("[virtmic] Change detected (config/profiles) -> hot-reload")
            reload_pipeline()
        if _child and _child.poll() is not None:
            print("[virtmic] pipeline crashed -> restart")
            reload_pipeline()

class ListWidget:
    def __init__(self, win, items=None, title="", idx=0):
        self.win = win
        self.title = title
        self.items = items or []
        self.idx = max(0, min(idx, len(self.items)-1)) if self.items else 0
        self.scroll = 0

    def set_items(self, items, keep_selection=True):
        old_item = self.items[self.idx] if (keep_selection and self.items and 0 <= self.idx < len(self.items)) else None
        self.items = items or []
        if keep_selection and old_item in self.items:
            self.idx = self.items.index(old_item)
        else:
            self.idx = 0
        self.scroll = 0

    def current(self):
        return self.items[self.idx] if self.items else None

    def move(self, delta):
        if not self.items: return
        self.idx = (self.idx + delta) % len(self.items)
        h, _ = self.win.getmaxyx()
        visible = h - 3
        if self.idx < self.scroll:
            self.scroll = self.idx
        elif self.idx >= self.scroll + visible:
            self.scroll = self.idx - visible + 1

    def draw(self, focused=False):
        self.win.erase()
        self.win.box()
        h, w = self.win.getmaxyx()
        title = f" {self.title} "
        self.win.addstr(0, 2, title, curses.A_BOLD | (curses.color_pair(2) if focused else curses.color_pair(3)))
        if not self.items:
            self.win.addstr(2, 2, "— empty —", curses.color_pair(4))
        else:
            visible = h - 3
            for i in range(visible):
                idx = self.scroll + i
                if idx >= len(self.items): break
                s = str(self.items[idx])[:w-4]
                attr = curses.A_REVERSE | curses.A_BOLD if idx == self.idx and focused else curses.A_NORMAL
                self.win.addstr(1+i+1, 2, s.ljust(w-4), attr)
        self.win.noutrefresh()

class SliderWidget:
    def __init__(self, win, title, minimum, maximum, step, value):
        self.win = win
        self.title = title
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.value = value

    def set(self, v):
        self.value = max(self.minimum, min(self.maximum, v))

    def move(self, delta):
        self.set(self.value + delta * self.step)

    def draw(self, focused=False, suffix=""):
        self.win.erase()
        self.win.box()
        h, w = self.win.getmaxyx()
        title = f" {self.title} "
        self.win.addstr(0, 2, title, curses.A_BOLD | (curses.color_pair(2) if focused else curses.color_pair(3)))
        bar_w = max(10, w - 8)
        rng = (self.maximum - self.minimum) or 1
        filled = int((self.value - self.minimum) / rng * bar_w)
        filled = max(0, min(bar_w, filled))
        bar = "█"*filled + " "*(bar_w - filled)
        self.win.addstr(2, 2, f"{self.value:>6.2f} {suffix}".ljust(w-4), curses.color_pair(5))
        self.win.addstr(4, 2, bar, curses.A_REVERSE if focused else curses.A_DIM)
        self.win.noutrefresh()

def _draw_footer(stdscr, text):
    h, w = stdscr.getmaxyx()
    y = h - 1
    try:
        stdscr.attron(curses.color_pair(1))
        if w >= 4:
            stdscr.addstr(y, 1, " " * (w - 2))
            stdscr.addstr(y, 2, text[: max(0, w - 4)])
        else:
            stdscr.addstr(y, 0, " ")
        stdscr.attroff(curses.color_pair(1))
        stdscr.noutrefresh()
    except curses.error:
        pass

def _layout(stdscr):
    h, w = stdscr.getmaxyx()
    min_h, min_w = 12, 60
    if h < min_h or w < min_w:
        return None
    col_w = max(24, w // 3 - 2)
    win_sources = curses.newwin(h - 4, col_w, 1, 1)
    mid_w = col_w
    win_cats = curses.newwin((h - 4) // 2, mid_w, 1, 2 + col_w)
    win_profs = curses.newwin(h - 4 - (h - 4) // 2, mid_w, 1 + (h - 4) // 2, 2 + col_w)
    right_x = 3 + col_w + mid_w
    right_w = max(20, w - right_x - 1)
    win_int = curses.newwin((h - 4) // 2, right_w, 1, right_x)
    win_vol = curses.newwin(h - 4 - (h - 4) // 2, right_w, 1 + (h - 4) // 2, right_x)
    return win_sources, win_cats, win_profs, win_int, win_vol

def draw_header(stdscr):
    stdscr.erase()
    stdscr.border()
    title = " VirtualMic • Interactive Configuration "
    try:
        stdscr.addstr(0, 2, title, curses.A_BOLD | curses.color_pair(2))
        stdscr.addstr(0, len(title) + 3,
                    " (Tab focus • ↑↓ navigate • ←→ adjust • S save • R reload • Q quit) ",
                    curses.color_pair(3))
    except curses.error:
        pass
    stdscr.noutrefresh()

def tui():
    cfg = load_config()
    def main(stdscr):
        curses.curs_set(0)
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_WHITE)  # footer
        curses.init_pair(2, curses.COLOR_CYAN, -1)
        curses.init_pair(3, curses.COLOR_MAGENTA, -1)
        curses.init_pair(4, curses.COLOR_YELLOW, -1)
        curses.init_pair(5, curses.COLOR_GREEN, -1)
        curses.init_pair(6, curses.COLOR_RED, -1)

        layout = _layout(stdscr)
        if not layout:
            stdscr.clear()
            stdscr.addstr(0, 0, "Enlarge the terminal (minimum 60x12).")
            stdscr.getch()
            return
        win_sources, win_cats, win_profs, win_int, win_vol = layout

        def refresh_data(keep_sel=True):
            nonlocal sourcesLW, catsLW, profsLW, intSW, volSW, vprof, cats
            sources = list_pulse_sources()
            vprof = load_profiles()
            cats = list(vprof.keys()) or ["—"]
            if cfg.get("category") not in vprof:
                cfg["category"] = cats[0]
            profs = list(vprof[cfg["category"]].keys())
            if cfg.get("profile") not in vprof[cfg["category"]]:
                cfg["profile"] = profs[0]

            sourcesLW.set_items(sources, keep_selection=True)
            if cfg.get("selected_source") in sources:
                sourcesLW.idx = sources.index(cfg["selected_source"])
            catsLW.set_items(cats, keep_selection=True)
            catsLW.idx = cats.index(cfg["category"])
            profsLW.set_items(profs, keep_selection=True)
            profsLW.idx = profs.index(cfg["profile"])
            intSW.set(float(cfg.get("intensity", 50)))
            volSW.set(float(cfg.get("volume", 1.0)))

        # Widgets
        sourcesLW = ListWidget(win_sources, title="Sources")
        catsLW = ListWidget(win_cats, title="Categories")
        profsLW = ListWidget(win_profs, title="Profiles")
        intSW = SliderWidget(win_int, title="Intensity", minimum=0, maximum=100, step=5, value=50.0)
        volSW = SliderWidget(win_vol, title="Volume", minimum=0.0, maximum=3.0, step=0.05, value=1.0)

        vprof = {}
        cats = []
        refresh_data(keep_sel=True)

        panes = ["sources", "cats", "profs", "int", "vol"]
        focus = 0

        def apply_selection_to_cfg():
            if sourcesLW.current(): cfg["selected_source"] = sourcesLW.current()
            if catsLW.current(): cfg["category"] = catsLW.current()
            profsLW.set_items(list(load_profiles()[cfg["category"]].keys()))
            if profsLW.current(): cfg["profile"] = profsLW.current()
            cfg["intensity"] = int(intSW.value)
            cfg["volume"] = float(round(volSW.value, 2))

        def draw_all():
            draw_header(stdscr)
            try:
                sourcesLW.draw(focused=(focus == 0))
                catsLW.draw(focused=(focus == 1))
                profsLW.draw(focused=(focus == 2))
                try:
                    pitch, tempo, _ = intensity_to_params(load_profiles(), cfg["category"], cfg["profile"], int(intSW.value))
                    suffix_i = f"(pitch {pitch:.2f} • tempo {tempo:.2f})"
                except Exception:
                    suffix_i = ""
                intSW.draw(focused=(focus == 3), suffix=suffix_i)
                volSW.draw(focused=(focus == 4), suffix="x")
            except curses.error:
                pass
            footer_txt = f"Virtual mic: {VIRT_SOURCE_DESC} • Selected: {cfg.get('selected_source') or '—'} • {cfg['category']} / {cfg['profile']}"
            _draw_footer(stdscr, footer_txt)
            curses.doupdate()

        draw_all()

        while True:
            ch = stdscr.getch()
            if ch == curses.KEY_RESIZE:
                layout = _layout(stdscr)
                if not layout:
                    stdscr.clear()
                    stdscr.addstr(0, 0, "Enlarge the terminal (minimum 60x12).")
                    stdscr.refresh()
                    continue
                win_sources, win_cats, win_profs, win_int, win_vol = layout
                sourcesLW.win, catsLW.win, profsLW.win = win_sources, win_cats, win_profs
                intSW.win, volSW.win = win_int, win_vol
                draw_all()
                continue

            if ch in (ord('q'), ord('Q'), 27):
                break
            elif ch in (ord('\t'), 9):
                focus = (focus + 1) % len(panes)
            elif ch == 353:  # Shift+Tab
                focus = (focus - 1) % len(panes)
            elif ch in (ord('r'), ord('R')):
                refresh_data(keep_sel=True)
            elif ch in (ord('s'), ord('S')):
                apply_selection_to_cfg()
                save_config(cfg)
                _draw_footer(stdscr, "Saved. Hot-reload applied to the service.")
            elif ch == curses.KEY_UP:
                if focus == 0: sourcesLW.move(-1)
                elif focus == 1: catsLW.move(-1)
                elif focus == 2: profsLW.move(-1)
                elif focus == 3: intSW.move(+1)
                elif focus == 4: volSW.move(+1)
            elif ch == curses.KEY_DOWN:
                if focus == 0: sourcesLW.move(+1)
                elif focus == 1: catsLW.move(+1)
                elif focus == 2: profsLW.move(+1)
                elif focus == 3: intSW.move(-1)
                elif focus == 4: volSW.move(-1)
            elif ch == curses.KEY_LEFT:
                if focus == 3: intSW.move(-1)
                elif focus == 4: volSW.move(-1)
            elif ch == curses.KEY_RIGHT:
                if focus == 3: intSW.move(+1)
                elif focus == 4: volSW.move(+1)
            elif ch in (10, 13):
                apply_selection_to_cfg()
                save_config(cfg)
                _draw_footer(stdscr, "Saved. Hot-reload applied to the service.")

            if focus == 1 and catsLW.current() and cfg.get("category") != catsLW.current():
                cfg["category"] = catsLW.current()
                profsLW.set_items(list(load_profiles()[cfg["category"]].keys()), keep_selection=False)

            draw_all()

    curses.wrapper(main)

def usage():
    print("virtmic  - TUI\n"
          "virtmic --run        # service mode (systemd)\n"
          "virtmic --print-cfg  # show config\n"
          "virtmic --help       # help")

if __name__ == "__main__":
    if "--run" in sys.argv:
        run_service_loop()
    elif "--print-cfg" in sys.argv:
        print(json.dumps(load_config(), ensure_ascii=False, indent=2))
    elif "--help" in sys.argv:
        usage()
    else:
        tui()
