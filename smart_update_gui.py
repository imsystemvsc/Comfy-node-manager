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

BASE_DIR = os.path.dirname(__file__)
PACKAGES_ROOT = os.path.abspath(os.path.join(BASE_DIR, "Data", "Packages"))
BACKUP_DIR = os.path.abspath(os.path.join(BASE_DIR, "Backups"))
CONFIG_FILE = os.path.join(BASE_DIR, "smart_update_config.ini")

# --- UTILS ---
def load_config():
    config = configparser.ConfigParser()
    if os.path.exists(CONFIG_FILE):
        config.read(CONFIG_FILE)
        if "SETTINGS" not in config: config["SETTINGS"] = DEFAULT_CONFIG
        return config["SETTINGS"]
    else:
        config["SETTINGS"] = DEFAULT_CONFIG
        with open(CONFIG_FILE, 'w') as f: config.write(f)
        return config["SETTINGS"]

def save_config(new_settings):
    config = configparser.ConfigParser()
    config["SETTINGS"] = new_settings
    with open(CONFIG_FILE, 'w') as f:
        config.write(f)

SETTINGS = load_config()

def find_comfy_installs():
    installs = []
    if os.path.exists(PACKAGES_ROOT):
        for item in os.listdir(PACKAGES_ROOT):
            full_path = os.path.join(PACKAGES_ROOT, item)
            if os.path.isdir(full_path) and os.path.exists(os.path.join(full_path, "custom_nodes")):
                installs.append(item)
    return installs if installs else ["No Installs Found"]

# --- THE APP ---
class ModernApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Stability Matrix Smart Manager v7.4.3 (Sort Fixed)")
        self.geometry("1400x950")
        
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.installs = find_comfy_installs()
        self.selected_install = ctk.StringVar()
        self.current_paths = {}
        self.all_nodes = []
        self.node_vars = {}
        self.checked_nodes = set()

        # Sidebar
        self.sidebar = ctk.CTkFrame(self, width=220, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(self.sidebar, text="SMART MANAGER", font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=20, pady=(30, 10))
        self.install_menu = ctk.CTkOptionMenu(self.sidebar, dynamic_resizing=False, variable=self.selected_install, values=self.installs, command=self.on_install_change)
        self.install_menu.grid(row=2, column=0, padx=20, pady=10)
        ctk.CTkButton(self.sidebar, text="Reload Context", command=self.reload_context, fg_color="transparent", border_width=2).grid(row=3, column=0, padx=20, pady=10)

        # Nunchaku Panel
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
        self.tab_install = self.main_view.add("Install New")
        self.tab_settings = self.main_view.add("Settings")

        self._build_updates_tab()
        self._build_install_tab()
        self._build_settings_tab()

        self.console = ctk.CTkTextbox(self, height=140, corner_radius=10, font=("Consolas", 13))
        self.console.grid(row=1, column=0, columnspan=2, padx=20, pady=(0, 20), sticky="ew")

        self._init_state()

    def log(self, msg):
        self.console.insert("end", f"[{dt.now().strftime('%H:%M:%S')}] {msg}\n")
        self.console.see("end")

    def _init_state(self):
        last = SETTINGS.get("LAST_SELECTED_INSTALL", "ComfyUI")
        if last in self.installs: self.selected_install.set(last)
        else: self.selected_install.set(self.installs[0])
        self.reload_context()

    def on_install_change(self, choice): self.reload_context()

    # --- UPDATES LOGIC ---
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

    def start_scan(self):
        for widget in self.update_scroll.winfo_children(): widget.destroy()
        self.node_vars = {}
        self.btn_scan.configure(state="disabled")
        self.log("Starting Deep Scan of custom nodes and requirements...")
        threading.Thread(target=self.run_scan, daemon=True).start()

    def check_requirements_detailed(self, path):
        req_file = os.path.join(path, "requirements.txt")
        if not os.path.exists(req_file): return []
        results = []
        site = self.current_paths.get('site')
        if site and os.path.exists(site) and site not in sys.path: sys.path.insert(0, site)
        try:
            with open(req_file, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith(('#', 'git+', 'http')): continue
                    parts = line.replace('>=', '==').replace('<=', '==').split('==')
                    pkg_name = parts[0].strip()
                    target_v_str = parts[1].strip() if len(parts) > 1 else "latest"
                    try:
                        installed_v_str = importlib.metadata.version(pkg_name)
                        if target_v_str != "latest":
                            if version.parse(installed_v_str) < version.parse(target_v_str):
                                results.append((pkg_name, installed_v_str, target_v_str, "UPDATE"))
                            elif version.parse(installed_v_str) > version.parse(target_v_str):
                                results.append((pkg_name, installed_v_str, target_v_str, "DOWNGR_BLOCKED"))
                    except importlib.metadata.PackageNotFoundError:
                        results.append((pkg_name, "None", target_v_str, "MISSING"))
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
            pip_needed = any(r[3] in ["UPDATE", "MISSING"] for r in lib_details)
            if git_needed or pip_needed:
                self.after(0, lambda n=os.path.basename(p), pt=p, g=git_needed, l=lib_details: self.add_update_row(n, pt, g, l))
                count += 1
        self.after(0, lambda: self.finish_scan(count))

    def add_update_row(self, name, path, git, libs):
        container = ctk.CTkFrame(self.update_scroll, fg_color="#2b2b2b", border_width=1, border_color="#454545")
        container.pack(fill="x", pady=5, padx=5)
        header = ctk.CTkFrame(container, fg_color="transparent")
        header.pack(fill="x", pady=5, padx=10)
        var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(header, text=name, variable=var, font=("Segoe UI", 16, "bold")).pack(side="left")
        if git: ctk.CTkLabel(header, text="CODE UPDATE AVAILABLE", font=("Segoe UI", 10, "bold"), fg_color="#1f6feb", corner_radius=4, padx=8).pack(side="right")
        if libs:
            details = ctk.CTkFrame(container, fg_color="#1e1e1e", corner_radius=4)
            details.pack(fill="x", padx=10, pady=(0, 10))
            for lib, curr, target, status in libs:
                row = ctk.CTkFrame(details, fg_color="transparent", height=20)
                row.pack(fill="x", padx=10, pady=2)
                color = "#d29922" if status == "UPDATE" else "#da3633"
                if status == "DOWNGR_BLOCKED": color = "#666666"
                ctk.CTkLabel(row, text=f"• {lib}:", width=140, anchor="w", font=("Segoe UI", 12, "bold")).pack(side="left")
                ctk.CTkLabel(row, text=f"Installed: {curr}", width=120, anchor="w").pack(side="left")
                ctk.CTkLabel(row, text=f"Target: {target}", width=120, anchor="w").pack(side="left")
                ctk.CTkLabel(row, text=f"[{status}]", text_color=color, font=("Segoe UI", 11, "bold")).pack(side="right")
        self.node_vars[path] = {"var": var, "git": git, "libs": libs, "name": name}

    def finish_scan(self, count):
        self.log(f"Deep scan complete. Found {count} items."); self.btn_scan.configure(state="normal")
        if count > 0: self.btn_do_update.configure(state="normal")
        else: ctk.CTkLabel(self.update_scroll, text="Your environment is optimized! 🎉", font=ctk.CTkFont(size=18), text_color="gray").pack(pady=40)

    # --- INSTALL LOGIC ---
    def _build_install_tab(self):
        self.tab_install.grid_columnconfigure(0, weight=1); self.tab_install.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(self.tab_install, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.search_var = tk.StringVar(); self.search_var.trace("w", self.filter_nodes_list)
        ctk.CTkEntry(bar, placeholder_text="Search 4000+ nodes...", textvariable=self.search_var, height=40).pack(side="left", fill="x", expand=True, padx=(0, 10))
        ctk.CTkButton(bar, text="Fetch Master List", height=40, command=self.start_fetch_list).pack(side="right")
        tree_container = ctk.CTkFrame(self.tab_install); tree_container.grid(row=1, column=0, sticky="nsew"); tree_container.grid_columnconfigure(0, weight=1); tree_container.grid_rowconfigure(0, weight=1)
        
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background="#2b2b2b", foreground="#ffffff", fieldbackground="#2b2b2b", borderwidth=0, rowheight=45, font=("Segoe UI", 13))
        style.configure("Treeview.Heading", background="#1e1e1e", foreground="white", relief="flat", font=("Segoe UI", 14, "bold"))
        style.map("Treeview", background=[('selected', '#1f6feb')])

        # RE-ADDED: Header Sorting Logic
        self.tree = ttk.Treeview(tree_container, columns=("sel", "name", "stars", "updated", "author", "desc"), show="headings", selectmode="browse")
        self.tree.heading("sel", text="[ ]", command=lambda: self.sort_tree("sel", False))
        self.tree.heading("name", text="Node Name", command=lambda: self.sort_tree("name", False))
        self.tree.heading("stars", text="⭐", command=lambda: self.sort_tree_num("stars", True))
        self.tree.heading("updated", text="Last Updated", command=lambda: self.sort_tree("updated", True))
        self.tree.heading("author", text="Author", command=lambda: self.sort_tree("author", False))
        self.tree.heading("desc", text="Description", command=lambda: self.sort_tree("desc", False))
        
        self.tree.column("sel", width=50, anchor="center")
        self.tree.column("name", width=300)
        self.tree.column("stars", width=80, anchor="center")
        self.tree.column("updated", width=140, anchor="center")
        self.tree.column("author", width=180)
        self.tree.column("desc", width=500)
        
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tree_container, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        
        self.tree.bind("<Button-1>", self.on_tree_click)
        self.tree.bind("<Button-3>", self.on_right_click)
        
        self.context_menu = tk.Menu(self, tearoff=0, font=("Segoe UI", 11), bg="#1e1e1e", fg="white")
        self.context_menu.add_command(label="Open GitHub Page ↗", command=self.open_current_node_link)
        self.btn_install = ctk.CTkButton(self.tab_install, text="Install Selected Nodes", font=ctk.CTkFont(size=16, weight="bold"), height=50, fg_color="#2ea043", command=self.install_checked_nodes)
        self.btn_install.grid(row=2, column=0, sticky="ew", pady=10)

    # --- SETTINGS TAB ---
    def _build_settings_tab(self):
        f = ctk.CTkFrame(self.tab_settings, fg_color="transparent"); f.pack(fill="both", expand=True, padx=20, pady=20)
        ctk.CTkLabel(f, text="Configuration", font=ctk.CTkFont(size=20, weight="bold")).pack(anchor="w", pady=(0, 20))
        self.entry_nun_ver = ctk.CTkEntry(f, placeholder_text="Nunchaku Version", height=40); self.entry_nun_ver.pack(fill="x", pady=5); self.entry_nun_ver.insert(0, SETTINGS.get("NUNCHAKU_VERSION", ""))
        self.chk_backup = ctk.CTkCheckBox(f, text="Enable Backups before Update"); self.chk_backup.pack(anchor="w", pady=20)
        if SETTINGS.getboolean("BACKUP_ENABLED", fallback=True): self.chk_backup.select()
        ctk.CTkButton(f, text="Save Settings", command=self.save_settings).pack(anchor="w")

    def save_settings(self):
        SETTINGS["NUNCHAKU_VERSION"] = self.entry_nun_ver.get(); SETTINGS["BACKUP_ENABLED"] = str(bool(self.chk_backup.get()))
        save_config(SETTINGS); self.log("Settings saved."); self.check_nunchaku()

    def reload_context(self):
        name = self.selected_install.get(); base = os.path.join(PACKAGES_ROOT, name)
        self.current_paths = {"root": base, "nodes": os.path.join(base, "custom_nodes"), "venv": os.path.join(base, "venv"), "site": os.path.join(base, "venv", "Lib", "site-packages"), "py": os.path.join(base, "venv", "Scripts", "python.exe")}
        if not os.path.exists(self.current_paths['py']): self.current_paths['py'] = sys.executable 
        SETTINGS["LAST_SELECTED_INSTALL"] = name; save_config(SETTINGS); self.log(f"Context switched to: {name}"); self.check_nunchaku()
        for w in self.update_scroll.winfo_children(): w.destroy()
        if self.all_nodes: self.filter_nodes_list()

    def get_git_status(self, path):
        try:
            subprocess.run(["git", "fetch"], cwd=path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            r = subprocess.run(["git", "rev-list", "--count", "HEAD..@{u}"], cwd=path, capture_output=True, text=True)
            return int(r.stdout.strip()) > 0
        except: return False

    def start_fetch_list(self):
        self.log("Fetching Master List..."); threading.Thread(target=self.run_fetch, daemon=True).start()

    def run_fetch(self):
        try:
            head = {'User-Agent': 'Mozilla/5.0'}
            req = urllib.request.Request(NODE_LIST_URL, headers=head)
            with urllib.request.urlopen(req) as r:
                raw = json.loads(r.read().decode()); nodes = raw.get("custom_nodes", raw)
            req = urllib.request.Request(NODE_STATS_URL, headers=head)
            with urllib.request.urlopen(req) as r:
                sdata = json.loads(r.read().decode())
                stats_map = {k.rstrip("/"): v for k, v in sdata.items()} if isinstance(sdata, dict) else {s.get("url", "").rstrip("/"): s for s in sdata}
            merged = []
            for n in nodes:
                url = n.get("reference", "").rstrip("/"); st = stats_map.get(url, {})
                d = str(st.get("last_pushed") or st.get("last_update") or "").split("T")[0]
                merged.append({"title": n.get("title", "Unknown"), "author": n.get("author", "Unknown"), "desc": n.get("description", ""), "ref": n.get("reference", ""), "stars": st.get("stars", 0), "updated": d})
            self.all_nodes = merged; self.after(0, self.finish_fetch)
        except Exception as e: self.log(f"Fetch Error: {e}")

    def finish_fetch(self): self.log(f"Loaded {len(self.all_nodes)} nodes."); self.filter_nodes_list()

    def filter_nodes_list(self, *args):
        q = self.search_var.get().lower(); [self.tree.delete(i) for i in self.tree.get_children()]
        path = self.current_paths.get('nodes', "")
        inst = [f.name for f in os.scandir(path) if f.is_dir()] if os.path.exists(path) else []
        for i, n in enumerate(self.all_nodes):
            if q in n["title"].lower() or q in n["desc"].lower():
                is_in = n["title"] in inst or n["title"].replace(" ", "_") in inst
                mark = "✔" if is_in else ("☑" if n["title"] in self.checked_nodes else "☐")
                self.tree.insert("", "end", values=(mark, n["title"], n["stars"], n["updated"], n["author"], n["desc"]), tags=('installed',) if is_in else (), iid=i)
        self.tree.tag_configure('installed', foreground="#2ea043")

    def on_tree_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and self.tree.identify_column(event.x) == "#1":
            vals = self.tree.item(iid, "values"); name = vals[1]
            if vals[0] == "✔": return
            if name in self.checked_nodes: self.checked_nodes.discard(name)
            else: self.checked_nodes.add(name)
            self.filter_nodes_list()

    def on_right_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid: self.tree.selection_set(iid); self.context_menu.post(event.x_root, event.y_root)

    def open_current_node_link(self):
        sel = self.tree.selection()
        if sel: 
            name = self.tree.item(sel[0], "values")[1]
            node = next((n for n in self.all_nodes if n["title"] == name), None)
            if node: webbrowser.open(node["ref"])

    def sort_tree(self, col, rev):
        l = [(self.tree.set(k, col), k) for k in self.tree.get_children('')]
        l.sort(reverse=rev)
        for i, (v, k) in enumerate(l): self.tree.move(k, '', i)
        self.tree.heading(col, command=lambda: self.sort_tree(col, not rev))

    def sort_tree_num(self, col, rev):
        l = []
        for k in self.tree.get_children(''):
            try: v = int(self.tree.set(k, col))
            except: v = 0
            l.append((v, k))
        l.sort(reverse=rev)
        for i, (v, k) in enumerate(l): self.tree.move(k, '', i)
        self.tree.heading(col, command=lambda: self.sort_tree_num(col, not rev))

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
        self.checked_nodes.clear(); self.after(0, lambda: [self.btn_install.configure(state="normal"), self.filter_nodes_list()])

    def start_update_process(self):
        targets = [{"path": k, **v} for k, v in self.node_vars.items() if v["var"].get()]
        self.btn_do_update.configure(state="disabled"); threading.Thread(target=self.run_updates, args=(targets,), daemon=True).start()

    def run_updates(self, targets):
        py = self.current_paths['py']
        for item in targets:
            self.log(f"Updating {item['name']}...")
            if SETTINGS.getboolean("BACKUP_ENABLED"):
                shutil.make_archive(os.path.join(BACKUP_DIR, f"{item['name']}_{dt.now().strftime('%Y%m%d_%H%M%S')}"), 'zip', item['path'])
            if item['git']: subprocess.run(["git", "pull"], cwd=item['path'], stdout=subprocess.DEVNULL)
            for lib, curr, target, status in item['libs']:
                if status == "UPDATE":
                    subprocess.run([py, "-m", "pip", "install", f"{lib}=={target}", "--no-deps"], cwd=item['path'])
            if os.path.exists(os.path.join(item['path'], "install.py")): subprocess.run([py, "install.py"], cwd=item['path'])
        self.log("Batch Update finished."); self.after(0, self.start_scan)

    def check_nunchaku(self):
        site = self.current_paths.get('site'); target = SETTINGS.get("NUNCHAKU_VERSION", "1.2.1")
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
        self.log("Installing Nunchaku..."); py = self.current_paths['py']; ver = SETTINGS.get("NUNCHAKU_VERSION", "1.2.1")
        try:
            res = subprocess.run([py, "-c", "import torch; print(torch.__version__)"], capture_output=True, text=True)
            tag = ".".join(res.stdout.strip().split('+')[0].split('.')[:2])
            cp = f"cp{sys.version_info.major}{sys.version_info.minor}"
            url = f"https://github.com/nunchaku-ai/nunchaku/releases/download/v{ver}/nunchaku-{ver}%2Bcu13.0torch{tag}-{cp}-{cp}-win_amd64.whl"
            subprocess.run([py, "-m", "pip", "install", url, "--no-deps", "--force-reinstall"], check=True)
            self.log("Nunchaku Done."); self.after(0, self.check_nunchaku)
        except Exception as e: self.log(f"Error: {e}"); self.after(0, lambda: self.btn_fix_nun.configure(state="normal"))

if __name__ == "__main__": app = ModernApp(); app.mainloop()