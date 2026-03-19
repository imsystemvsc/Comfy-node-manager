import os
import sys
import subprocess
import importlib.metadata
import shutil
import configparser
import threading
import json
import urllib.request
import webbrowser
import tkinter as tk
import re
from tkinter import ttk, messagebox
from datetime import datetime as dt
from packaging import version

# --- TRY IMPORTING MODERN LIB ---
try:
    import customtkinter as ctk
except ImportError:
    tk.messagebox.showerror("Missing Libraries", "Please run the launcher again to install dependencies.")
    sys.exit(1)

# --- CONFIGURATION ---
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("dark-blue")

DEFAULT_CONFIG = {
    "NUNCHAKU_VERSION": "1.2.1",
    "BACKUP_ENABLED": "True",
    "MAX_RETRIES": "3",
    "LAST_SELECTED_INSTALL": "ComfyUI" 
}

NODE_LIST_URL = "https://raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/custom-node-list.json"
NODE_STATS_URL = "https://raw.githubusercontent.com/ltdrdata/ComfyUI-Manager/main/github-stats.json"

# --- SMART PATHS FOR SUBFOLDER ARCHITECTURE ---
BASE_DIR = os.path.dirname(__file__) 
MATRIX_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..")) 

PACKAGES_ROOT = os.path.abspath(os.path.join(MATRIX_ROOT, "Data", "Packages"))
BACKUP_DIR = os.path.abspath(os.path.join(BASE_DIR, "Backups"))
CONFIG_FILE = os.path.join(BASE_DIR, "smart_update_config.ini")
HISTORY_FILE = os.path.join(BASE_DIR, "rollback_history.json") 

# --- UTILS ---
def load_config():
    config = configparser.ConfigParser()
    if os.path.exists(CONFIG_FILE):
        config.read(CONFIG_FILE)
        if "SETTINGS" not in config: config["SETTINGS"] = DEFAULT_CONFIG
        if "IGNORED" not in config: config["IGNORED"] = {}
        return config
    else:
        config["SETTINGS"] = DEFAULT_CONFIG
        config["IGNORED"] = {}
        with open(CONFIG_FILE, 'w') as f: config.write(f)
        return config

def save_config(config_obj):
    with open(CONFIG_FILE, 'w') as f:
        config_obj.write(f)

CONFIG = load_config()

def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r') as f: return json.load(f)
        except: pass
    return {}

def save_history(h_dict):
    with open(HISTORY_FILE, 'w') as f:
        json.dump(h_dict, f, indent=4)

def find_comfy_installs():
    installs = []
    if os.path.exists(PACKAGES_ROOT):
        for item in os.listdir(PACKAGES_ROOT):
            full_path = os.path.join(PACKAGES_ROOT, item)
            if os.path.isdir(full_path) and os.path.exists(os.path.join(full_path, "custom_nodes")):
                installs.append(item)
    return installs if installs else ["No Installs Found"]

def normalize_git_ref(url):
    if not url: return ""
    clean = url.lower().strip()
    for prefix in ["https://github.com/", "http://github.com/", "git@github.com:", "github.com/"]:
        if clean.startswith(prefix):
            clean = clean[len(prefix):]
    if clean.endswith(".git"):
        clean = clean[:-4]
    return clean.rstrip("/")

def parse_req_file(filepath):
    """Extracts raw package names from a requirements.txt file."""
    pkgs = []
    if not os.path.exists(filepath): return pkgs
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                line = line.split('#')[0].strip() 
                if not line or line.startswith(('git+', 'http', '@', '-e', '-r', '--')): continue
                pkg_name = re.split(r'(==|>=|<=|~=|!=|>|<)', line)[0].strip().lower()
                pkg_name = pkg_name.split('[')[0].strip() 
                if pkg_name: pkgs.append(pkg_name)
    except: pass
    return pkgs

# --- UNIVERSAL TOOLTIP CLASS ---
class ToolTip:
    def __init__(self, widget):
        self.widget = widget
        self.tipwindow = None
        self.id = None
        self.x = self.y = 0

    def showtip(self, text, x, y):
        if self.tipwindow:
            self.hidetip()
        self.text = text
        if not self.text: return
        self.tipwindow = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(1)
        tw.wm_geometry("+%d+%d" % (x + 15, y + 20))
        label = tk.Label(tw, text=self.text, justify=tk.LEFT,
                       background="#2b2b2b", fg="#ffffff", relief=tk.SOLID, borderwidth=1,
                       font=("Segoe UI", 12), wraplength=450)
        label.pack(ipadx=8, ipady=8)

    def hidetip(self):
        tw = self.tipwindow
        self.tipwindow = None
        if tw: tw.destroy()

# --- THE APP ---
class ModernApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Stability Matrix Smart Manager v10.2")
        
        w, h = 1280, 800
        ws = self.winfo_screenwidth()
        hs = self.winfo_screenheight()
        x = (ws/2) - (w/2)
        y = (hs/2) - (h/2)
        if y < 30: y = 50
        self.geometry(f'{w}x{h}+{int(x)}+{int(y)}')
        try: self.state('zoomed')
        except: pass
        
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.installs = find_comfy_installs()
        self.selected_install = ctk.StringVar()
        self.current_paths = {}
        self.all_nodes = []     
        self.node_vars = {}
        self.installed_links = {} 
        self.update_links = {}    
        self.checked_nodes = set()
        
        # FIX: Initialize the universal Tooltip object globally here
        self.tooltip = ToolTip(self)
        self.last_tooltip_row = None
        self.last_tooltip_col = None
        
        self.env_packages = []

        # Sidebar
        self.sidebar = ctk.CTkFrame(self, width=220, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(self.sidebar, text="SMART MANAGER", font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=20, pady=(30, 10))
        self.install_menu = ctk.CTkOptionMenu(self.sidebar, dynamic_resizing=False, variable=self.selected_install, values=self.installs, command=self.on_install_change)
        self.install_menu.grid(row=2, column=0, padx=20, pady=10)
        ctk.CTkButton(self.sidebar, text="Reload Context", command=self.reload_context, fg_color="transparent", border_width=2).grid(row=3, column=0, padx=20, pady=10)

        # Nunchaku
        self.nun_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.nun_frame.grid(row=5, column=0, padx=20, pady=20, sticky="ew")
        self.nun_status = ctk.CTkLabel(self.nun_frame, text="Checking...", font=ctk.CTkFont(size=12))
        self.nun_status.pack(anchor="w")
        self.btn_fix_nun = ctk.CTkButton(self.nun_frame, text="Install/Fix", height=32, state="disabled", command=self.start_nunchaku_install)
        self.btn_fix_nun.pack(fill="x", pady=5)

        # Tabs
        self.main_view = ctk.CTkTabview(self, corner_radius=10)
        self.main_view.grid(row=0, column=1, padx=20, pady=10, sticky="nsew")
        
        self.tab_updates = self.main_view.add("Updates")
        self.tab_installed = self.main_view.add("Installed")
        self.tab_install = self.main_view.add("Install New")
        self.tab_env = self.main_view.add("Environment")
        self.tab_settings = self.main_view.add("Settings")

        self._build_updates_tab()
        self._build_installed_tab() 
        self._build_install_tab()
        self._build_env_tab()
        self._build_settings_tab()

        self.console = ctk.CTkTextbox(self, height=140, corner_radius=10, font=("Consolas", 13))
        self.console.grid(row=1, column=0, columnspan=2, padx=20, pady=(0, 20), sticky="ew")

        self._init_state()

    def log(self, msg):
        self.console.insert("end", f"[{dt.now().strftime('%H:%M:%S')}] {msg}\n")
        self.console.see("end")

    def _init_state(self):
        last = CONFIG["SETTINGS"].get("LAST_SELECTED_INSTALL", "ComfyUI")
        if last in self.installs: self.selected_install.set(last)
        else: self.selected_install.set(self.installs[0])
        self.reload_context()
        self.start_fetch_list()

    def on_install_change(self, choice): self.reload_context()

    def get_remote_url(self, path):
        git_conf = os.path.join(path, ".git", "config")
        if os.path.exists(git_conf):
            try:
                with open(git_conf, 'r') as f:
                    content = f.read()
                    if "url = " in content:
                        return content.split("url = ")[1].split("\n")[0].strip()
            except: pass
        return ""

    # --- ENVIRONMENT TAB ---
    def _build_env_tab(self):
        self.tab_env.grid_columnconfigure(0, weight=1)
        self.tab_env.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self.tab_env, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        
        self.env_search_var = tk.StringVar()
        self.env_search_var.trace("w", self.filter_env_list)
        ctk.CTkEntry(bar, placeholder_text="Search installed libraries...", textvariable=self.env_search_var, height=40).pack(side="left", fill="x", expand=True, padx=(0, 10))
        
        self.lbl_env_count = ctk.CTkLabel(bar, text="0 Packages", font=ctk.CTkFont(size=14, weight="bold"))
        self.lbl_env_count.pack(side="left", padx=10)
        
        # Legend (Fixed emoji rendering issue)
        legend_frame = ctk.CTkFrame(bar, fg_color="transparent")
        legend_frame.pack(side="left", padx=20)
        ctk.CTkLabel(legend_frame, text="■ Outdated", text_color="#d29922", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=10)
        ctk.CTkLabel(legend_frame, text="■ Rollback Available", text_color="#58a6ff", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=10)
        ctk.CTkLabel(legend_frame, text="■ Both", text_color="#bc8cff", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=10)
        
        self.btn_refresh_env = ctk.CTkButton(bar, text="Deep Scan Environment", command=self.start_refresh_env, width=200, height=40)
        self.btn_refresh_env.pack(side="right")

        tree_frame = ctk.CTkFrame(self.tab_env)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.grid_columnconfigure(0, weight=1)
        tree_frame.grid_rowconfigure(0, weight=1)

        cols = ("name", "version", "latest", "reqs")
        self.tree_env = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        
        self.tree_env.heading("name", text="Library Name", command=lambda: self.sort_tree(self.tree_env, "name", False))
        self.tree_env.heading("version", text="Installed Version", command=lambda: self.sort_tree(self.tree_env, "version", False))
        self.tree_env.heading("latest", text="Latest Version", command=lambda: self.sort_tree(self.tree_env, "latest", False))
        self.tree_env.heading("reqs", text="Required By (Hover for full list)", command=lambda: self.sort_tree(self.tree_env, "reqs", False))
        
        self.tree_env.column("name", width=300)
        self.tree_env.column("version", width=150)
        self.tree_env.column("latest", width=150)
        self.tree_env.column("reqs", width=500)
        
        self.tree_env.grid(row=0, column=0, sticky="nsew")
        
        self.tree_env.tag_configure('odd', background='#2b2b2b')
        self.tree_env.tag_configure('even', background='#232323')
        self.tree_env.tag_configure('odd_outdated', background='#2b2b2b', foreground='#d29922') 
        self.tree_env.tag_configure('even_outdated', background='#232323', foreground='#d29922')
        self.tree_env.tag_configure('odd_rollback', background='#2b2b2b', foreground='#58a6ff') 
        self.tree_env.tag_configure('even_rollback', background='#232323', foreground='#58a6ff')
        self.tree_env.tag_configure('odd_both', background='#2b2b2b', foreground='#bc8cff') 
        self.tree_env.tag_configure('even_both', background='#232323', foreground='#bc8cff')

        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree_env.xview)
        hsb.grid(row=1, column=0, sticky="ew")
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree_env.yview)
        vsb.grid(row=0, column=1, sticky="ns")
        self.tree_env.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self.ctx_env = tk.Menu(self, tearoff=0, bg="#2b2b2b", fg="white")
        self.tree_env.bind("<Button-3>", self.on_env_right_click)
        self.tree_env.bind("<Motion>", lambda e: self.on_universal_motion(e, self.tree_env))
        self.tree_env.bind("<Leave>", lambda e: self.tooltip.hidetip())

    def start_refresh_env(self):
        self.btn_refresh_env.configure(state="disabled")
        threading.Thread(target=self.run_refresh_env, daemon=True).start()

    def run_refresh_env(self):
        py = self.current_paths.get('py')
        if not py or not os.path.exists(py):
            self.after(0, lambda: self.btn_refresh_env.configure(state="normal", text="Deep Scan Environment"))
            return
        
        try:
            self.after(0, lambda: self.btn_refresh_env.configure(text="Scanning dependencies..."))
            dep_map = {}
            
            root_path = self.current_paths.get('root', "")
            if os.path.exists(root_path):
                for file in os.listdir(root_path):
                    if file.startswith("requirements") and file.endswith(".txt"):
                        for pkg in parse_req_file(os.path.join(root_path, file)):
                            if pkg not in dep_map: dep_map[pkg] = set()
                            dep_map[pkg].add("[CORE]")
                            
            nodes_path = self.current_paths.get('nodes', "")
            if os.path.exists(nodes_path):
                for node in os.listdir(nodes_path):
                    node_req = os.path.join(nodes_path, node, "requirements.txt")
                    if os.path.exists(node_req):
                        for pkg in parse_req_file(node_req):
                            if pkg not in dep_map: dep_map[pkg] = set()
                            dep_map[pkg].add(node)

            self.after(0, lambda: self.btn_refresh_env.configure(text="Reading local libs..."))
            res = subprocess.run([py, "-m", "pip", "list", "--format=json"], capture_output=True, text=True, check=True)
            self.env_packages = json.loads(res.stdout)
            
            self.after(0, lambda: self.btn_refresh_env.configure(text="Checking PyPI for updates... (Wait)"))
            res_out = subprocess.run([py, "-m", "pip", "list", "--outdated", "--format=json", "--disable-pip-version-check"], capture_output=True, text=True)
            
            outdated_dict = {}
            if res_out.returncode == 0 and res_out.stdout.strip():
                try:
                    outdated_list = json.loads(res_out.stdout)
                    outdated_dict = {p["name"].lower(): p.get("latest_version", "") for p in outdated_list}
                except: pass
            
            for pkg in self.env_packages:
                name_lower = pkg.get("name", "").lower()
                if name_lower in outdated_dict:
                    pkg["latest_version"] = outdated_dict[name_lower]
                else:
                    pkg["latest_version"] = pkg.get("version", "")
                
                reqs = list(dep_map.get(name_lower, []))
                if not reqs and "-" in name_lower: reqs = list(dep_map.get(name_lower.replace("-", "_"), []))
                if not reqs and "_" in name_lower: reqs = list(dep_map.get(name_lower.replace("_", "-"), []))
                
                reqs.sort(key=lambda x: (x != "[CORE]", x.lower()))
                pkg["reqs"] = ", ".join(reqs)
                    
        except Exception as e:
            self.log(f"Error reading python environment: {e}")
            self.env_packages = []
            
        self.after(0, self.finish_refresh_env)

    def finish_refresh_env(self):
        self.btn_refresh_env.configure(state="normal", text="Deep Scan Environment")
        self.filter_env_list()

    def filter_env_list(self, *args):
        q = self.env_search_var.get().lower()
        for i in self.tree_env.get_children():
            self.tree_env.delete(i)
            
        history = load_history()
        count = 0
        
        for pkg in self.env_packages:
            name = pkg.get("name", "")
            version = pkg.get("version", "")
            latest = pkg.get("latest_version", version)
            reqs = pkg.get("reqs", "")
            
            if q in name.lower() or q in version.lower() or q in latest.lower() or q in reqs.lower():
                is_outdated = (version != latest) and latest != ""
                can_rollback = name in history and len(history[name]) > 0
                
                base_tag = 'even' if count % 2 == 0 else 'odd'
                if is_outdated and can_rollback: tag = f"{base_tag}_both"
                elif is_outdated: tag = f"{base_tag}_outdated"
                elif can_rollback: tag = f"{base_tag}_rollback"
                else: tag = base_tag
                
                self.tree_env.insert("", "end", values=(name, version, latest, reqs), tags=(tag,))
                count += 1
                
        self.lbl_env_count.configure(text=f"{count} Libraries")

    # --- DYNAMIC CONTEXT MENU FOR ENV ---
    def on_env_right_click(self, event):
        iid = self.tree_env.identify_row(event.y)
        if iid:
            self.tree_env.selection_set(iid)
            vals = self.tree_env.item(iid, "values")
            pkg_name = vals[0]
            curr_ver = vals[1]
            latest_ver = vals[2]
            
            self.ctx_env.delete(0, tk.END)
            
            needs_update = (latest_ver and latest_ver != curr_ver)
            history = load_history()
            can_rollback = (pkg_name in history and len(history[pkg_name]) > 0)
            
            if needs_update or can_rollback:
                if needs_update:
                    self.ctx_env.add_command(label=f"⭐ Update {pkg_name} to v{latest_ver}", 
                                           command=lambda p=pkg_name, o=curr_ver, n=latest_ver: self.do_env_update(p, o, n))
                if can_rollback:
                    prev_ver = history[pkg_name][-1]
                    self.ctx_env.add_command(label=f"⏪ Rollback to v{prev_ver}", 
                                           command=lambda p=pkg_name: self.do_env_rollback(p))
                self.ctx_env.add_separator()

            self.ctx_env.add_command(label="Copy Name & Version", command=self.copy_env_package)
            self.ctx_env.add_command(label="Copy Upgrade Command", command=self.copy_env_upgrade)
            self.ctx_env.add_separator()
            self.ctx_env.add_command(label="Open PyPI Page ↗", command=self.open_env_pypi)
            self.ctx_env.add_command(label="Search Changelog ↗", command=self.search_env_changelog)
            
            self.ctx_env.post(event.x_root, event.y_root)

    # --- PIP ACTIONS ---
    def do_env_update(self, pkg, old_v, new_v):
        if not messagebox.askyesno("Update Library", f"Are you sure you want to update '{pkg}' from {old_v} to {new_v}?"): 
            return
        threading.Thread(target=self._pip_worker_update, args=(pkg, old_v, new_v), daemon=True).start()

    def _pip_worker_update(self, pkg, old_v, new_v):
        py = self.current_paths['py']
        self.log(f"Updating {pkg} to {new_v}...")
        try:
            res = subprocess.run([py, "-m", "pip", "install", f"{pkg}=={new_v}", "--no-deps"], capture_output=True, text=True)
            if res.returncode == 0:
                self.log(f"Success! {pkg} updated to {new_v}.")
                h = load_history()
                if pkg not in h: h[pkg] = []
                h[pkg].append(old_v)
                save_history(h)
            else:
                self.log(f"Update failed: {res.stderr}")
        except Exception as e:
            self.log(f"Error: {e}")
        self.after(0, self.start_refresh_env)

    def do_env_rollback(self, pkg):
        h = load_history()
        if pkg not in h or not h[pkg]: return
        target_v = h[pkg][-1] 
        if not messagebox.askyesno("Rollback Library", f"Are you sure you want to rollback '{pkg}' to version {target_v}?"): 
            return
        threading.Thread(target=self._pip_worker_rollback, args=(pkg, target_v), daemon=True).start()

    def _pip_worker_rollback(self, pkg, target_v):
        py = self.current_paths['py']
        self.log(f"Rolling back {pkg} to {target_v}...")
        try:
            res = subprocess.run([py, "-m", "pip", "install", f"{pkg}=={target_v}", "--no-deps"], capture_output=True, text=True)
            if res.returncode == 0:
                self.log(f"Success! {pkg} rolled back to {target_v}.")
                h = load_history()
                if pkg in h and h[pkg]:
                    h[pkg].pop()
                    save_history(h)
            else:
                self.log(f"Rollback failed: {res.stderr}")
        except Exception as e:
            self.log(f"Error: {e}")
        self.after(0, self.start_refresh_env)

    def copy_env_package(self):
        sel = self.tree_env.selection()
        if not sel: return
        vals = self.tree_env.item(sel[0], "values")
        text = f"{vals[0]}=={vals[1]}"
        self.clipboard_clear()
        self.clipboard_append(text)
        self.log(f"Copied to clipboard: {text}")
        
    def copy_env_upgrade(self):
        sel = self.tree_env.selection()
        if not sel: return
        vals = self.tree_env.item(sel[0], "values")
        text = f"pip install {vals[0]}=={vals[2]}"
        self.clipboard_clear()
        self.clipboard_append(text)
        self.log(f"Copied to clipboard: {text}")
        
    def open_env_pypi(self):
        sel = self.tree_env.selection()
        if not sel: return
        pkg_name = self.tree_env.item(sel[0], "values")[0]
        webbrowser.open(f"https://pypi.org/project/{pkg_name}/")

    def search_env_changelog(self):
        sel = self.tree_env.selection()
        if not sel: return
        pkg_name = self.tree_env.item(sel[0], "values")[0]
        webbrowser.open(f"https://www.google.com/search?q={pkg_name}+python+changelog+release+notes")

    # --- UNIVERSAL TOOLTIP HANDLER ---
    def on_universal_motion(self, event, tree):
        """Works for any treeview based on column index logic"""
        iid = tree.identify_row(event.y)
        col = tree.identify_column(event.x)
        
        if not col or not iid:
            self.tooltip.hidetip()
            self.last_tooltip_row = None
            self.last_tooltip_col = None
            return

        try:
            col_idx = int(col.replace('#', '')) - 1
        except: return

        is_target_col = False
        if tree == getattr(self, 'tree', None) and col_idx == 5: is_target_col = True 
        elif tree == getattr(self, 'tree_installed', None) and col_idx == 2: is_target_col = True 
        elif tree == getattr(self, 'tree_env', None) and col_idx == 3: is_target_col = True 

        if is_target_col:
            if iid == self.last_tooltip_row and col == self.last_tooltip_col:
                return 
                
            vals = tree.item(iid, "values")
            if vals and len(vals) > col_idx:
                text = vals[col_idx]
                if text and len(text) > 30: 
                    self.tooltip.showtip(text, event.x_root, event.y_root)
                    self.last_tooltip_row = iid
                    self.last_tooltip_col = col
                    return
                    
        self.tooltip.hidetip()
        self.last_tooltip_row = None
        self.last_tooltip_col = None

    # --- UPDATES TAB ---
    def _build_updates_tab(self):
        self.tab_updates.grid_columnconfigure(0, weight=1)
        self.tab_updates.grid_rowconfigure(1, weight=1)
        ctrl = ctk.CTkFrame(self.tab_updates, fg_color="transparent")
        ctrl.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        
        self.btn_scan = ctk.CTkButton(ctrl, text="Deep Scan for Updates", command=self.start_scan)
        self.btn_scan.pack(side="left")
        
        self.btn_do_update = ctk.CTkButton(ctrl, text="Update Selected", state="disabled", fg_color="#2ea043", command=self.start_update_process)
        self.btn_do_update.pack(side="right")
        
        self.update_scroll = ctk.CTkScrollableFrame(self.tab_updates, label_text="Scan Results & Conflicts")
        self.update_scroll.grid(row=1, column=0, sticky="nsew")

        self.ctx_updates = tk.Menu(self, tearoff=0, bg="#2b2b2b", fg="white")
        self.ctx_updates.add_command(label="Open GitHub Page ↗", command=self.open_update_github)

    def start_scan(self):
        for widget in self.update_scroll.winfo_children(): widget.destroy()
        self.node_vars = {}
        self.update_links = {}
        self.btn_scan.configure(state="disabled")
        self.log("Starting Deep Scan...")
        threading.Thread(target=self.run_scan, daemon=True).start()

    def check_requirements_detailed(self, path):
        req_file = os.path.join(path, "requirements.txt")
        if not os.path.exists(req_file): return []
        
        node_folder = os.path.basename(path)
        if CONFIG["IGNORED"].getboolean(node_folder, fallback=False): return [] 

        results = []
        site = self.current_paths.get('site')
        if site and os.path.exists(site) and site not in sys.path: sys.path.insert(0, site)
        importlib.invalidate_caches() 

        try:
            with open(req_file, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith(('#', 'git+', 'http', '@')): continue
                    parts = re.split(r'(==|>=|<=|~=|!=|>|<)', line)
                    pkg_name = parts[0].strip()
                    target_ver = parts[2].strip() if len(parts) >= 3 else "latest"
                    try:
                        try: installed_ver = importlib.metadata.version(pkg_name)
                        except: installed_ver = importlib.metadata.version(pkg_name.replace("_", "-"))

                        if target_ver != "latest":
                            if version.parse(installed_ver) < version.parse(target_ver):
                                results.append((pkg_name, installed_ver, target_ver, "UPDATE"))
                            elif version.parse(installed_ver) > version.parse(target_ver):
                                results.append((pkg_name, installed_ver, target_ver, "DOWNGR_BLOCKED"))
                    except importlib.metadata.PackageNotFoundError:
                        results.append((pkg_name, "None", target_ver, "MISSING"))
        except: pass
        finally:
            if site and site in sys.path: sys.path.remove(site)
        return results

    def run_scan(self):
        path = self.current_paths.get('nodes', "")
        if not os.path.exists(path): return
        count = 0
        nodes = [f.path for f in os.scandir(path) if f.is_dir()]
        
        for p in nodes:
            if not os.path.exists(os.path.join(p, ".git")): continue
            
            git_needed = self.get_git_status(p)
            lib_details = self.check_requirements_detailed(p)
            action_needed = any(r[3] in ["UPDATE", "MISSING"] for r in lib_details)
            
            if git_needed or action_needed:
                url = self.get_remote_url(p)
                self.after(0, lambda n=os.path.basename(p), pt=p, g=git_needed, l=lib_details, u=url: self.add_update_row(n, pt, g, l, u))
                count += 1
        
        self.after(0, lambda: self.finish_scan(count))

    def show_git_diff(self, path, name):
        try:
            cmd = ["git", "log", "HEAD..@{u}", "--pretty=format:%h - %s (%cr)"]
            res = subprocess.run(cmd, cwd=path, capture_output=True, text=True)
            msg = res.stdout.strip() or "No commit details available."
            popup = ctk.CTkToplevel(self)
            popup.overrideredirect(True); popup.geometry("800x500")
            x = self.winfo_x() + (self.winfo_width() // 2) - 400
            y = self.winfo_y() + (self.winfo_height() // 2) - 250
            if y < 0: y = 20
            popup.geometry(f"+{x}+{y}")
            popup.attributes('-topmost', True)
            title_bar = ctk.CTkFrame(popup, height=40, fg_color="#1f1f1f", corner_radius=0); title_bar.pack(fill="x")
            def start_move(e): popup.x = e.x; popup.y = e.y
            def do_move(e): popup.geometry(f"+{popup.winfo_x() + e.x - popup.x}+{popup.winfo_y() + e.y - popup.y}")
            title_bar.bind("<ButtonPress-1>", start_move); title_bar.bind("<B1-Motion>", do_move)
            ctk.CTkLabel(title_bar, text=f"Changes for {name}", font=("Segoe UI", 12, "bold")).pack(side="left", padx=15, pady=5)
            ctk.CTkButton(title_bar, text="✕", width=30, fg_color="transparent", hover_color="#da3633", command=popup.destroy).pack(side="right", padx=5)
            ctk.CTkLabel(popup, text="Pending Commits:", font=("Segoe UI", 18, "bold")).pack(pady=(20, 10), padx=20, anchor="w")
            txt = ctk.CTkTextbox(popup, wrap="word", font=("Consolas", 14))
            txt.pack(fill="both", expand=True, padx=20, pady=(0, 20))
            txt.insert("0.0", msg); txt.configure(state="disabled")
            ctk.CTkButton(popup, text="Close", command=popup.destroy, width=150, height=40).pack(pady=(0, 20))
        except Exception as e: tk.messagebox.showerror("Error", f"Could not fetch logs: {e}")

    def ignore_node_deps(self, node_name):
        if tk.messagebox.askyesno("Ignore Dependencies", f"Stop checking requirements for '{node_name}'?"):
            CONFIG["IGNORED"][node_name] = "True"
            save_config(CONFIG); self.start_scan()

    def on_update_right_click(self, event, name):
        self.selected_update_node = name
        self.ctx_updates.post(event.x_root, event.y_root)

    def open_update_github(self):
        url = self.update_links.get(self.selected_update_node, "")
        if url: webbrowser.open(url)

    def add_update_row(self, name, path, git, libs, url):
        self.update_links[name] = url
        container = ctk.CTkFrame(self.update_scroll, fg_color="#2b2b2b", border_width=1, border_color="#454545")
        container.pack(fill="x", pady=5, padx=5)
        header = ctk.CTkFrame(container, fg_color="transparent"); header.pack(fill="x", pady=5, padx=10)
        header.bind("<Button-3>", lambda e: self.on_update_right_click(e, name))
        var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(header, text=name, variable=var, font=("Segoe UI", 16, "bold")).pack(side="left")
        btn_frame = ctk.CTkFrame(header, fg_color="transparent"); btn_frame.pack(side="right")
        if git: 
            ctk.CTkLabel(btn_frame, text="CODE UPDATE", font=("Segoe UI", 10, "bold"), fg_color="#1f6feb", corner_radius=4, padx=8).pack(side="left", padx=5)
            ctk.CTkButton(btn_frame, text="📄 View Changes", width=100, height=24, fg_color="#333333", hover_color="#444444", command=lambda: self.show_git_diff(path, name)).pack(side="left", padx=5)
        if libs:
            ctk.CTkButton(btn_frame, text="🚫 Ignore Libs", width=90, height=24, fg_color="#333333", hover_color="#da3633", command=lambda: self.ignore_node_deps(name)).pack(side="left", padx=5)
        if libs:
            details = ctk.CTkFrame(container, fg_color="#1e1e1e", corner_radius=4); details.pack(fill="x", padx=10, pady=(0, 10))
            for lib, curr, target, status in libs:
                row = ctk.CTkFrame(details, fg_color="transparent", height=20); row.pack(fill="x", padx=10, pady=2)
                color = "#d29922" if status == "UPDATE" else "#da3633"
                if status == "DOWNGR_BLOCKED": color = "#666666"
                ctk.CTkLabel(row, text=f"• {lib}:", width=140, anchor="w", font=("Segoe UI", 12, "bold")).pack(side="left")
                ctk.CTkLabel(row, text=f"Installed: {curr}", width=120, anchor="w").pack(side="left")
                ctk.CTkLabel(row, text=f"Target: {target}", width=120, anchor="w").pack(side="left")
                ctk.CTkLabel(row, text=f"[{status}]", text_color=color, font=("Segoe UI", 11, "bold")).pack(side="right")
        self.node_vars[path] = {"var": var, "git": git, "libs": libs, "name": name}

    def finish_scan(self, count):
        self.log(f"Deep scan complete. Found {count} items.")
        self.btn_scan.configure(state="normal")
        if count > 0: self.btn_do_update.configure(state="normal")
        else: ctk.CTkLabel(self.update_scroll, text="Your environment is optimized! 🎉", font=ctk.CTkFont(size=18), text_color="gray").pack(pady=40)

    def start_update_process(self):
        targets = [{"path": k, **v} for k, v in self.node_vars.items() if v["var"].get()]
        self.btn_do_update.configure(state="disabled"); threading.Thread(target=self.run_updates, args=(targets,), daemon=True).start()

    def run_updates(self, targets):
        py = self.current_paths['py']
        for item in targets:
            self.log(f"Processing {item['name']}...")
            if CONFIG["SETTINGS"].getboolean("BACKUP_ENABLED", fallback=True):
                shutil.make_archive(os.path.join(BACKUP_DIR, f"{item['name']}_{dt.now().strftime('%Y%m%d_%H%M%S')}"), 'zip', item['path'])
            if item['git']: 
                subprocess.run(["git", "pull"], cwd=item['path'], stdout=subprocess.DEVNULL)
                self.log(f"  > Code Updated")
            for lib, curr, target, status in item['libs']:
                if status in ["UPDATE", "MISSING"]:
                    spec = lib if target == "latest" else f"{lib}=={target}"
                    self.log(f"  > Installing {spec}...")
                    subprocess.run([py, "-m", "pip", "install", spec, "--no-deps"], cwd=item['path'], stdout=subprocess.DEVNULL)
            if os.path.exists(os.path.join(item['path'], "install.py")): 
                subprocess.run([py, "install.py"], cwd=item['path'])
        self.log("Batch Process finished."); self.after(0, self.start_scan)

    # --- INSTALLED TAB ---
    def _build_installed_tab(self):
        self.tab_installed.grid_columnconfigure(0, weight=1)
        self.tab_installed.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self.tab_installed, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        
        self.lbl_installed_count = ctk.CTkLabel(bar, text="0 Nodes Installed", font=ctk.CTkFont(size=14, weight="bold"))
        self.lbl_installed_count.pack(side="left", padx=10)
        
        ctk.CTkButton(bar, text="Refresh List", command=self.refresh_installed_list, width=100).pack(side="right")

        tree_frame = ctk.CTkFrame(self.tab_installed)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.grid_columnconfigure(0, weight=1)
        tree_frame.grid_rowconfigure(0, weight=1)

        cols = ("folder", "author", "desc")
        self.tree_installed = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        
        self.tree_installed.heading("folder", text="Folder Name", command=lambda: self.sort_tree(self.tree_installed, "folder", False))
        self.tree_installed.heading("author", text="Author / Origin", command=lambda: self.sort_tree(self.tree_installed, "author", False))
        self.tree_installed.heading("desc", text="Description (Hover for Full Text)", command=lambda: self.sort_tree(self.tree_installed, "desc", False))
        
        self.tree_installed.column("folder", width=250)
        self.tree_installed.column("author", width=200)
        self.tree_installed.column("desc", width=600) 
        
        self.tree_installed.grid(row=0, column=0, sticky="nsew")
        
        self.tree_installed.tag_configure('odd', background='#2b2b2b')
        self.tree_installed.tag_configure('even', background='#232323') 

        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree_installed.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree_installed.configure(yscrollcommand=sb.set)

        self.tree_installed.bind("<Button-3>", self.on_installed_right_click)
        self.tree_installed.bind("<Motion>", lambda e: self.on_universal_motion(e, self.tree_installed))
        self.tree_installed.bind("<Leave>", lambda e: self.tooltip.hidetip())

        self.btn_uninstall = ctk.CTkButton(self.tab_installed, text="Uninstall Selected", fg_color="#da3633", hover_color="#b52a27", command=self.uninstall_selected_node)
        self.btn_uninstall.grid(row=2, column=0, sticky="ew", pady=10)

        self.ctx_installed = tk.Menu(self, tearoff=0, bg="#2b2b2b", fg="white")
        self.ctx_installed.add_command(label="Open Folder", command=self.open_installed_folder)
        self.ctx_installed.add_command(label="Open GitHub Page ↗", command=self.open_installed_github)
        self.ctx_installed.add_separator()
        self.ctx_installed.add_command(label="Uninstall", command=self.uninstall_selected_node)

    def refresh_installed_list(self):
        path = self.current_paths.get('nodes', "")
        if not os.path.exists(path): return

        for i in self.tree_installed.get_children():
            self.tree_installed.delete(i)

        dirs = [d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)) and d not in ["__pycache__", ".git"]]
        self.lbl_installed_count.configure(text=f"{len(dirs)} Nodes Installed")

        url_map = {}
        for n in self.all_nodes:
            clean = normalize_git_ref(n.get("ref", ""))
            if clean: url_map[clean] = n

        for idx, folder in enumerate(dirs):
            full_path = os.path.join(path, folder)
            author = "Unknown (Local)"
            desc = ""
            matched_data = None
            git_url = self.get_remote_url(full_path)
            clean_local = normalize_git_ref(git_url)
            
            if clean_local and clean_local in url_map:
                matched_data = url_map[clean_local]
            
            if not matched_data:
                for key, data in url_map.items():
                    if key.endswith(f"/{folder.lower()}"):
                        matched_data = data
                        break

            if matched_data:
                author = matched_data.get("author", "Unknown")
                desc = matched_data.get("desc", matched_data.get("description", ""))
            elif git_url:
                try: author = f"Git: {git_url.split('/')[-2]}"
                except: author = "Git Repository"

            tag = 'even' if idx % 2 == 0 else 'odd'
            self.tree_installed.insert("", "end", values=(folder, author, desc), tags=(tag, git_url))
            self.installed_links[folder] = git_url

    def on_installed_right_click(self, event):
        iid = self.tree_installed.identify_row(event.y)
        if iid:
            self.tree_installed.selection_set(iid)
            self.ctx_installed.post(event.x_root, event.y_root)

    def open_installed_folder(self):
        sel = self.tree_installed.selection()
        if not sel: return
        folder = self.tree_installed.item(sel[0], "values")[0]
        path = os.path.join(self.current_paths['nodes'], folder)
        os.startfile(path)

    def open_installed_github(self):
        sel = self.tree_installed.selection()
        if not sel: return
        folder = self.tree_installed.item(sel[0], "values")[0]
        url = self.installed_links.get(folder, "")
        if url: webbrowser.open(url)
        else: messagebox.showinfo("No Link", "No Git URL found for this node.")

    def uninstall_selected_node(self):
        sel = self.tree_installed.selection()
        if not sel: return
        folder = self.tree_installed.item(sel[0], "values")[0]
        path = os.path.join(self.current_paths['nodes'], folder)
        if messagebox.askyesno("Uninstall", f"Are you sure you want to delete:\n{folder}\n\nThis cannot be undone."):
            try:
                def remove_readonly(func, path, excinfo):
                    os.chmod(path, 0o777)
                    func(path)
                shutil.rmtree(path, onerror=remove_readonly)
                self.log(f"Uninstalled {folder}")
                self.refresh_installed_list()
                self.start_scan()
                self.filter_nodes_list()
            except Exception as e:
                self.log(f"Uninstall failed: {e}")
                messagebox.showerror("Error", f"Could not delete folder:\n{e}")

    # --- INSTALL TAB (UNCHANGED) ---
    def _build_install_tab(self):
        self.tab_install.grid_columnconfigure(0, weight=1); self.tab_install.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(self.tab_install, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.search_var = tk.StringVar(); self.search_var.trace("w", self.filter_nodes_list)
        ctk.CTkEntry(bar, placeholder_text="Search 4000+ nodes...", textvariable=self.search_var, height=40).pack(side="left", fill="x", expand=True, padx=(0, 10))
        ctk.CTkButton(bar, text="Fetch Master List", height=40, command=self.start_fetch_list).pack(side="right")
        tree_container = ctk.CTkFrame(self.tab_install); tree_container.grid(row=1, column=0, sticky="nsew"); tree_container.grid_columnconfigure(0, weight=1); tree_container.grid_rowconfigure(0, weight=1)
        style = ttk.Style(); style.theme_use("clam"); style.configure("Treeview", background="#2b2b2b", foreground="#ffffff", fieldbackground="#2b2b2b", borderwidth=0, rowheight=45, font=("Segoe UI", 13)); style.configure("Treeview.Heading", background="#1e1e1e", foreground="white", relief="flat", font=("Segoe UI", 14, "bold")); style.map("Treeview", background=[('selected', '#1f6feb')])
        self.tree = ttk.Treeview(tree_container, columns=("sel", "name", "stars", "updated", "author", "desc"), show="headings", selectmode="browse")
        
        self.tree.heading("sel", text="[ ]", command=lambda: self.sort_tree(self.tree, "sel", False))
        self.tree.heading("name", text="Node Name", command=lambda: self.sort_tree(self.tree, "name", False))
        self.tree.heading("stars", text="⭐", command=lambda: self.sort_tree_num(self.tree, "stars", True))
        self.tree.heading("updated", text="Last Updated", command=lambda: self.sort_tree(self.tree, "updated", True))
        self.tree.heading("author", text="Author", command=lambda: self.sort_tree(self.tree, "author", False))
        self.tree.heading("desc", text="Description (Hover for Full Text)", command=lambda: self.sort_tree(self.tree, "desc", False))
        
        self.tree.column("sel", width=40, anchor="center")
        self.tree.column("name", width=300)
        self.tree.column("stars", width=60, anchor="center")
        self.tree.column("updated", width=100, anchor="center")
        self.tree.column("author", width=150)
        self.tree.column("desc", width=500)
        
        self.tree.tag_configure('odd', background='#2b2b2b')
        self.tree.tag_configure('even', background='#232323') 

        self.tree.grid(row=0, column=0, sticky="nsew"); sb = ttk.Scrollbar(tree_container, orient="vertical", command=self.tree.yview); sb.grid(row=0, column=1, sticky="ns"); self.tree.configure(yscrollcommand=sb.set)
        
        self.tree.bind("<Button-1>", self.on_tree_click); self.tree.bind("<Button-3>", self.on_right_click)
        self.tree.bind("<Motion>", lambda e: self.on_universal_motion(e, self.tree)) 
        self.tree.bind("<Leave>", lambda e: self.tooltip.hidetip())

        self.context_menu = tk.Menu(self, tearoff=0, font=("Segoe UI", 11), bg="#1e1e1e", fg="white"); self.context_menu.add_command(label="Open GitHub Page ↗", command=self.open_current_node_link)
        self.btn_install = ctk.CTkButton(self.tab_install, text="Install Selected Nodes", font=ctk.CTkFont(size=16, weight="bold"), height=50, fg_color="#2ea043", command=self.install_checked_nodes); self.btn_install.grid(row=2, column=0, sticky="ew", pady=10)

    # --- SETTINGS TAB ---
    def _build_settings_tab(self):
        f = ctk.CTkFrame(self.tab_settings, fg_color="transparent"); f.pack(fill="both", expand=True, padx=20, pady=20)
        ctk.CTkLabel(f, text="Configuration", font=ctk.CTkFont(size=20, weight="bold")).pack(anchor="w", pady=(0, 20))
        self.entry_nun_ver = ctk.CTkEntry(f, placeholder_text="Nunchaku Version", height=40); self.entry_nun_ver.pack(fill="x", pady=5); self.entry_nun_ver.insert(0, CONFIG["SETTINGS"].get("NUNCHAKU_VERSION", ""))
        self.chk_backup = ctk.CTkCheckBox(f, text="Enable Backups before Update"); self.chk_backup.pack(anchor="w", pady=20)
        if CONFIG["SETTINGS"].getboolean("BACKUP_ENABLED", fallback=True): self.chk_backup.select()
        ctk.CTkButton(f, text="Save Settings", command=self.save_settings).pack(anchor="w")

    def save_settings(self):
        CONFIG["SETTINGS"]["NUNCHAKU_VERSION"] = self.entry_nun_ver.get(); CONFIG["SETTINGS"]["BACKUP_ENABLED"] = str(bool(self.chk_backup.get()))
        save_config(CONFIG); self.log("Settings saved."); self.check_nunchaku()

    # --- SHARED BACKEND ---
    def reload_context(self):
        name = self.selected_install.get(); base = os.path.join(PACKAGES_ROOT, name)
        self.current_paths = {"root": base, "nodes": os.path.join(base, "custom_nodes"), "venv": os.path.join(base, "venv"), "site": os.path.join(base, "venv", "Lib", "site-packages"), "py": os.path.join(base, "venv", "Scripts", "python.exe")}
        if not os.path.exists(self.current_paths['py']): self.current_paths['py'] = sys.executable 
        CONFIG["SETTINGS"]["LAST_SELECTED_INSTALL"] = name; save_config(CONFIG); self.log(f"Context switched to: {name}"); self.check_nunchaku()
        for w in self.update_scroll.winfo_children(): w.destroy()
        if self.all_nodes: self.filter_nodes_list()
        try: self.refresh_installed_list()
        except: pass
        try: self.start_refresh_env()
        except: pass

    def get_git_status(self, path):
        try:
            subprocess.run(["git", "fetch"], cwd=path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            r = subprocess.run(["git", "rev-list", "--count", "HEAD..@{u}"], cwd=path, capture_output=True, text=True)
            return int(r.stdout.strip()) > 0
        except: return False

    def start_fetch_list(self):
        self.log("Syncing with Cloud Master List..."); threading.Thread(target=self.run_fetch, daemon=True).start()

    def run_fetch(self):
        try:
            head = {'User-Agent': 'Mozilla/5.0'}
            req = urllib.request.Request(NODE_LIST_URL, headers=head)
            with urllib.request.urlopen(req) as r: raw = json.loads(r.read().decode()); nodes = raw.get("custom_nodes", raw)
            req = urllib.request.Request(NODE_STATS_URL, headers=head)
            try:
                with urllib.request.urlopen(req) as r:
                    sdata = json.loads(r.read().decode())
                    stats_map = {k.rstrip("/"): v for k, v in sdata.items()} if isinstance(sdata, dict) else {s.get("url", "").rstrip("/"): s for s in sdata}
            except: stats_map = {}
            merged = []
            for n in nodes:
                url = n.get("reference", "").rstrip("/"); st = stats_map.get(url, {})
                d = str(st.get("last_pushed") or st.get("last_update") or "").split("T")[0]
                merged.append({"title": n.get("title", "Unknown"), "author": n.get("author", "Unknown"), "desc": n.get("description", ""), "ref": n.get("reference", ""), "stars": st.get("stars", 0), "updated": d})
            self.all_nodes = merged; self.after(0, self.finish_fetch)
        except Exception as e: self.log(f"Fetch Error: {e}")

    def finish_fetch(self): 
        self.log(f"Successfully loaded {len(self.all_nodes)} nodes from the community database.")
        self.filter_nodes_list()
        self.refresh_installed_list()

    def filter_nodes_list(self, *args):
        q = self.search_var.get().lower(); [self.tree.delete(i) for i in self.tree.get_children()]
        path = self.current_paths.get('nodes', "")
        inst = [f.name for f in os.scandir(path) if f.is_dir()] if os.path.exists(path) else []
        for i, n in enumerate(self.all_nodes):
            if q in n["title"].lower() or q in n["desc"].lower():
                is_in = n["title"] in inst or n["title"].replace(" ", "_") in inst
                mark = "✔" if is_in else ("☑" if n["title"] in self.checked_nodes else "☐")
                
                tag = 'even' if i % 2 == 0 else 'odd'
                if is_in: tag = 'installed'
                
                self.tree.insert("", "end", values=(mark, n["title"], n["stars"], n["updated"], n["author"], n["desc"]), tags=(tag,), iid=i)
        
        self.tree.tag_configure('installed', foreground="#2ea043")

    def on_tree_click(self, event):
        iid = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        if iid and col == "#1":
            vals = self.tree.item(iid, "values"); name = vals[1]
            if vals[0] == "✔": return
            if name in self.checked_nodes: self.checked_nodes.discard(name)
            else: self.checked_nodes.add(name)
            new_mark = "☐" if name not in self.checked_nodes else "☑"
            self.tree.item(iid, values=(new_mark, *vals[1:]))

    def on_right_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid: self.tree.selection_set(iid); self.context_menu.post(event.x_root, event.y_root)

    def open_current_node_link(self):
        sel = self.tree.selection()
        if sel: 
            name = self.tree.item(sel[0], "values")[1]
            node = next((n for n in self.all_nodes if n["title"] == name), None)
            if node: webbrowser.open(node["ref"])

    def sort_tree(self, tree, col, rev):
        l = [(tree.set(k, col), k) for k in tree.get_children('')]; l.sort(reverse=rev)
        for i, (v, k) in enumerate(l): tree.move(k, '', i)
        tree.heading(col, command=lambda: self.sort_tree(tree, col, not rev))

    def sort_tree_num(self, tree, col, rev):
        l = []
        for k in tree.get_children(''):
            try: v = int(tree.set(k, col))
            except: v = 0
            l.append((v, k))
        l.sort(reverse=rev)
        for i, (v, k) in enumerate(l): tree.move(k, '', i)
        tree.heading(col, command=lambda: self.sort_tree_num(tree, col, not rev))

    def install_checked_nodes(self):
        targets = [(n["title"], n["ref"]) for n in self.all_nodes if n["title"] in self.checked_nodes]
        self.btn_install.configure(state="disabled"); threading.Thread(target=self.run_install_batch, args=(targets,), daemon=True).start()

    def run_install_batch(self, targets):
        py = self.current_paths['py']
        for name, url in targets:
            self.log(f"Installing {name}..."); folder = url.split("/")[-1].replace(".git", ""); dest = os.path.join(self.current_paths['nodes'], folder)
            if not os.path.exists(dest):
                try: subprocess.run(["git", "clone", url, dest], check=True)
                except: self.log(f"Clone Fail: {name}"); continue
            if os.path.exists(os.path.join(dest, "requirements.txt")): subprocess.run([py, "-m", "pip", "install", "-r", "requirements.txt", "--no-deps", "--extra-index-url", "https://download.pytorch.org/whl/nightly/cu130"], cwd=dest)
            if os.path.exists(os.path.join(dest, "install.py")): subprocess.run([py, "install.py"], cwd=dest)
            self.log(f"Installed {name}")
        self.checked_nodes.clear(); self.after(0, lambda: [self.btn_install.configure(state="normal"), self.filter_nodes_list(), self.refresh_installed_list()])

    def check_nunchaku(self):
        site = self.current_paths.get('site'); target = CONFIG["SETTINGS"].get("NUNCHAKU_VERSION", "1.2.1")
        if site and os.path.exists(site) and site not in sys.path: sys.path.insert(0, site)
        importlib.invalidate_caches()
        try:
            v = importlib.metadata.version("nunchaku")
            if target in v: self.nun_status.configure(text=f"✔ Active: v{v}", text_color="#2ea043"); self.btn_fix_nun.configure(state="disabled")
            else: self.nun_status.configure(text=f"⚠ Mismatch: Found v{v}", text_color="#d29922"); self.btn_fix_nun.configure(state="normal")
        except: self.nun_status.configure(text="✖ Not Installed", text_color="#f85149"); self.btn_fix_nun.configure(state="normal")
        finally:
            if site in sys.path: sys.path.remove(site)

    def start_nunchaku_install(self):
        self.btn_fix_nun.configure(state="disabled"); threading.Thread(target=self.run_nunchaku, daemon=True).start()

    def run_nunchaku(self):
        self.log("Installing Nunchaku..."); py = self.current_paths['py']; ver = CONFIG["SETTINGS"].get("NUNCHAKU_VERSION", "1.2.1")
        try:
            res = subprocess.run([py, "-c", "import torch; print(torch.__version__)"], capture_output=True, text=True)
            tag = ".".join(res.stdout.strip().split('+')[0].split('.')[:2])
            cp = f"cp{sys.version_info.major}{sys.version_info.minor}"
            url = f"https://github.com/nunchaku-ai/nunchaku/releases/download/v{ver}/nunchaku-{ver}%2Bcu13.0torch{tag}-{cp}-{cp}-win_amd64.whl"
            subprocess.run([py, "-m", "pip", "install", url, "--no-deps", "--force-reinstall"], check=True)
            self.log("Nunchaku Done."); self.after(0, self.check_nunchaku)
        except Exception as e: self.log(f"Error: {e}"); self.after(0, lambda: self.btn_fix_nun.configure(state="normal"))

if __name__ == "__main__": app = ModernApp(); app.mainloop()