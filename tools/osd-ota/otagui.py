#!/usr/bin/env python3
"""Tk GUI to see which software runs on the merkurboards of a net and to update them over the air.

    python3 otagui.py [--config FILE]

The node list comes from the web page of the border router (routes), the
software of each node from its ota/status resource.  Select a node, choose the
example directory (App) and the role (leaf / router / always-on router), press
Update: the image is built in the container (tools/osd-docker/dmake) for the
other flash partition with the PAN id and channel of the configuration,
uploaded, the node is rebooted and its new status is read.  The new partition
is only kept after "Set OK"; a reset before that returns to the old software.

Needs: python3 with tkinter and aiocoap, docker with the image of
tools/osd-docker, a route to the border router (tunslip6).
"""
import argparse
import asyncio
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from tkinter.scrolledtext import ScrolledText

from aiocoap import Context

import otacfg
import otaflow
from coapota import OtaError

COLUMNS = (("node", "Node", 60), ("app", "App", 170), ("git", "Git", 105), ("dirty", "Dirty", 45),
           ("part", "Part", 40), ("ok", "Ok", 45), ("pan", "PAN", 55), ("ch", "Ch", 35),
           ("role", "Role", 60), ("rdc", "Radio", 60), ("state", "State", 200))


class FlowUi:
    """Bridge from the flows (event loop thread) to the Tk thread."""

    def __init__(self, app):
        self.app = app

    def log(self, text):
        self.app.post(self.app.log, text)

    def progress(self, done, total, text):
        self.app.post(self.app.set_progress, done, total, text)

    def state(self, addr, text):
        self.app.post(self.app.set_state, addr, text)


class App:
    def __init__(self, root, cfg_path=None, show_errors=True):
        self.root = root
        self.cfg_path = cfg_path
        self.cfg = otacfg.load(cfg_path)
        self.show_errors = show_errors
        self.q = queue.Queue()
        self.data = {}              # address -> {"status", "info", "error", "state"}
        self.routed = None          # addresses in the border router's route table (None: not read yet)
        self.busy = False
        self.ctx = None
        self.ui = FlowUi(self)
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.build_widgets()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    # ------------------------------------------------------------ widgets

    def build_widgets(self):
        r = self.root
        r.title("OSD OTA update")
        r.geometry("1100x640")
        bar = ttk.Frame(r, padding=4)
        bar.pack(fill="x")
        self.btn_refresh = ttk.Button(bar, text="Refresh", command=self.refresh)
        self.btn_refresh.pack(side="left")
        self.btn_add = ttk.Button(bar, text="Add node...", command=self.add_node)
        self.btn_add.pack(side="left", padx=4)
        self.btn_forget = ttk.Button(bar, text="Forget node", command=self.forget_selected)
        self.btn_forget.pack(side="left")
        ttk.Button(bar, text="Settings...", command=self.settings).pack(side="left", padx=4)
        self.net_label = ttk.Label(bar)
        self.net_label.pack(side="right")

        self.tree = ttk.Treeview(r, columns=[c[0] for c in COLUMNS], show="headings", selectmode="extended")
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w", stretch=(key == "state"))
        self.tree.pack(fill="both", expand=True, padx=4)
        self.tree.tag_configure("bad", foreground="#b00000")
        self.tree.tag_configure("new", foreground="#a05000")
        self.tree.tag_configure("old", foreground="#707070")
        self.tree.tag_configure("gone", foreground="#9a9a9a")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        det = ttk.LabelFrame(r, text="Selected node", padding=6)
        det.pack(fill="x", padx=4, pady=4)
        ttk.Label(det, text="App").grid(row=0, column=0, sticky="w")
        self.app_var = tk.StringVar()
        self.app_box = ttk.Combobox(det, textvariable=self.app_var, width=28,
                                    values=otacfg.examples(self.cfg["repo"]))
        self.app_box.grid(row=0, column=1, padx=4)
        ttk.Label(det, text="Role").grid(row=0, column=2, padx=(12, 0))
        self.role_var = tk.StringVar()
        self.role_box = ttk.Combobox(det, textvariable=self.role_var, state="readonly", width=26,
                                     values=[n for n, _ in otacfg.ROLES])
        self.role_box.grid(row=0, column=3, padx=4)
        self.force_var = tk.BooleanVar()
        ttk.Checkbutton(det, text="allow PAN/channel change", variable=self.force_var).grid(
            row=0, column=4, padx=12)
        self.app_box.bind("<<ComboboxSelected>>", self.on_choice)
        self.app_box.bind("<FocusOut>", self.on_choice)
        self.role_box.bind("<<ComboboxSelected>>", self.on_choice)
        self.btn_update = ttk.Button(det, text="Update (build, upload, reboot)", command=self.update_selected)
        self.btn_update.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.btn_reboot = ttk.Button(det, text="Reboot", command=self.reboot_selected)
        self.btn_reboot.grid(row=1, column=2, sticky="w", pady=(6, 0), padx=(12, 0))
        self.btn_setok = ttk.Button(det, text="Set OK (keep this software)", command=self.setok_selected)
        self.btn_setok.grid(row=1, column=3, sticky="w", pady=(6, 0), padx=4)
        self.actions = [self.btn_refresh, self.btn_add, self.btn_forget, self.btn_update, self.btn_reboot,
                        self.btn_setok]

        pf = ttk.Frame(r)
        pf.pack(fill="x", padx=4)
        self.bar = ttk.Progressbar(pf, mode="determinate", maximum=100)
        self.bar.pack(side="left", fill="x", expand=True)
        self.bar_label = ttk.Label(pf, width=34)
        self.bar_label.pack(side="left", padx=6)

        self.logbox = ScrolledText(r, height=10, state="disabled", font=("TkFixedFont", 9))
        self.logbox.pack(fill="both", padx=4, pady=4)
        self.show_net()

    def show_net(self):
        self.net_label.configure(text="PAN %s  channel %s  border router [%s]" % (
            self.cfg["panid"], self.cfg["channel"], self.cfg["br_address"]))

    # ------------------------------------------------------------ thread plumbing

    def post(self, fn, *args):
        self.q.put((fn, args))

    def poll(self):
        try:
            while True:
                fn, args = self.q.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def run(self, title, coro_fn):
        """Run coro_fn(ctx) on the event loop; one job at a time."""
        if self.busy:
            return
        self.set_busy(True)

        async def wrapper():
            try:
                if self.ctx is None:
                    self.ctx = await Context.create_client_context()
                await coro_fn(self.ctx)
            except (OtaError, otacfg.BuildError, OSError, ValueError) as e:
                self.post(self.fail, title, str(e))
            finally:
                self.post(self.set_progress, None, None, "")
                self.post(self.set_busy, False)
        asyncio.run_coroutine_threadsafe(wrapper(), self.loop)

    def fail(self, title, text):
        self.log("ERROR (%s): %s" % (title, text))
        if self.show_errors:
            messagebox.showerror(title, text)

    def set_busy(self, busy):
        self.busy = busy
        for b in self.actions:
            b.configure(state="disabled" if busy else "normal")

    def log(self, text):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", text + "\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def set_progress(self, done, total, text):
        self.bar_label.configure(text=text)
        if done is None:
            self.bar.configure(mode="indeterminate" if text else "determinate")
            if text:
                self.bar.start(60)
            else:
                self.bar.stop()
                self.bar.configure(value=0)
        else:
            self.bar.stop()
            self.bar.configure(mode="determinate", value=100.0 * done / total)

    # ------------------------------------------------------------ node list

    def row_values(self, addr):
        d = self.data[addr]
        st, info = d.get("status"), d.get("info")
        ok = ""
        if info:
            ok = "yes" if info["ok"][info["active"]] else "NO"
        part = str(info["active"]) if info else (st or {}).get("part", "")
        s = st or {}
        state = d.get("state") or d.get("error") or ""
        if info and not d.get("state"):
            if not info["ok"][info["active"]]:
                if info["default"] != info["active"]:
                    state = "not marked ok: a reset returns to partition %d" % info["default"]
                else:
                    state = "not marked ok (Set OK is needed before an update)"
            elif not st:
                state = "OTA, no ota/status (old software)"
        return (otacfg.short_name(addr), s.get("app", ""), s.get("git", ""), s.get("dirty", ""), part, ok,
                s.get("pan", ""), s.get("ch", ""), s.get("role", ""), s.get("rdc", ""), state)

    def gone(self, addr):
        return self.routed is not None and addr not in self.routed

    def tags(self, addr):
        d = self.data[addr]
        if self.gone(addr):
            return ("gone",)
        info = d.get("info")
        if d.get("error") or (d.get("state") or "").startswith("failed"):
            return ("bad",)
        if info and not info["ok"][info["active"]]:
            return ("new",)
        return ()

    def refresh_row(self, addr):
        if not self.tree.exists(addr):
            self.tree.insert("", "end", iid=addr)
        self.tree.item(addr, values=self.row_values(addr), tags=self.tags(addr))

    def set_state(self, addr, text):
        self.data.setdefault(addr, {})["state"] = text
        self.refresh_row(addr)

    def set_nodes(self, addrs, routed):
        self.routed = set(routed)
        for a in list(self.tree.get_children()):
            if a not in addrs:
                self.tree.delete(a)
        for a in addrs:
            self.data.setdefault(a, {})
            self.refresh_row(a)

    def set_node_data(self, addr, res):
        d = self.data.setdefault(addr, {})
        d.update(status=res["status"], info=res["info"], error=res["error"], state="")
        self.refresh_row(addr)
        if addr in self.tree.selection()[:1]:
            self.on_select()

    def refresh(self):
        cfg = dict(self.cfg)

        async def job(ctx):
            self.ui.progress(None, None, "reading border router")
            try:
                routes = await self.loop.run_in_executor(None, otacfg.fetch_routes, cfg["br_address"])
            except OSError as e:
                raise OtaError("border router [%s]: %s" % (cfg["br_address"], e))
            routed = [r["addr"] for r in routes]
            addrs = list(routed)
            for a in cfg["nodes"]:
                if a not in addrs:
                    addrs.append(a)
            self.post(self.set_nodes, addrs, routed)
            self.ui.log("%d nodes: %s" % (len(addrs), " ".join(
                otacfg.short_name(a) + ("" if a in routed else " (not in route table)") for a in addrs)))
            for i, a in enumerate(addrs):
                self.ui.progress(i, len(addrs), "reading %s" % otacfg.short_name(a))
                if a in routed:
                    self.post(self.set_node_data, a, await otaflow.read_node(ctx, a))
                else:       # the border router has no route: the node cannot be reached
                    self.post(self.set_node_data, a,
                              {"status": None, "info": None, "error": "not in route table"})
        self.run("Refresh", job)

    def add_node(self):
        addr = simpledialog.askstring("Add node", "IPv6 address of the node:", parent=self.root)
        if addr and addr.strip():
            self.cfg["nodes"].setdefault(addr.strip().lower(), {})
            otacfg.save(self.cfg, self.cfg_path)
            self.refresh()

    def forget_selected(self):
        sel = self.selected()
        if not sel:
            return
        for a in sel:
            self.cfg["nodes"].pop(a, None)
            if self.gone(a):
                self.tree.delete(a)
                self.data.pop(a, None)
                self.log("%s forgotten" % otacfg.short_name(a))
            else:
                self.log("%s: stored App/role forgotten; it is in the route table and stays in the list"
                         % otacfg.short_name(a))
        otacfg.save(self.cfg, self.cfg_path)

    # ------------------------------------------------------------ selection and choices

    def selected(self):
        return [a for a in self.tree.get_children() if a in self.tree.selection()]

    def choice(self, addr):
        """(app, role) of a node: configured, else what it reports."""
        c = self.cfg["nodes"].get(addr, {})
        if not c.get("app"):        # an entry without App is only "known node", not a choice
            c = {}
        st = self.data.get(addr, {}).get("status")
        app = c.get("app") or (st or {}).get("app", "")
        role = c.get("role")
        if role is None:
            role = otaflow.role_of(st)
        return app, (role if role is not None else 0)

    def on_select(self, _event=None):
        sel = self.selected()
        if not sel:
            return
        app, role = self.choice(sel[0])
        self.app_var.set(app)
        self.role_var.set(otacfg.ROLES[role][0])

    def on_choice(self, _event=None):
        """Remember App/role of the selected node, only if they differ from what is shown as its choice."""
        sel = self.selected()
        if not sel:
            return
        app = self.app_var.get().strip()
        name = self.role_var.get()
        role = [n for n, _ in otacfg.ROLES].index(name) if name else 0
        if not app or (app, role) == self.choice(sel[0]):
            return
        self.cfg["nodes"].setdefault(sel[0], {}).update(app=app, role=role)
        otacfg.save(self.cfg, self.cfg_path)

    # ------------------------------------------------------------ actions

    def update_selected(self):
        sel = self.selected()
        if not sel:
            return
        self.on_choice()
        todo = [(a,) + self.choice(a) for a in sel]
        if any(not app for _, app, _ in todo):
            self.fail("Update", "choose an App for every selected node")
            return
        lines = ["%s: %s as %s" % (otacfg.short_name(a), app, otacfg.ROLES[role][0]) for a, app, role in todo]
        if self.show_errors and not messagebox.askyesno(
                "Update", "Build and upload with PAN %s, channel %s:\n\n%s\n\nContinue?" % (
                    self.cfg["panid"], self.cfg["channel"], "\n".join(lines))):
            return
        cfg, force = dict(self.cfg), self.force_var.get()

        async def job(ctx):
            errors = []
            for a, app, role in todo:
                try:
                    await otaflow.update(ctx, cfg, a, app, role, self.ui, force)
                except (OtaError, otacfg.BuildError, OSError, ValueError) as e:
                    errors.append("%s: %s" % (otacfg.short_name(a), e))
                    self.ui.log("ERROR %s: %s" % (a, e))
                    self.ui.state(a, "failed: %s" % str(e).split(":")[0][:60])
                    continue
                self.post(self.set_node_data, a, await otaflow.read_node(ctx, a))
            if errors:
                raise OtaError("\n".join(errors))
        self.run("Update", job)

    def reboot_selected(self):
        sel = self.selected()
        if not sel:
            return

        async def job(ctx):
            for a in sel:
                await otaflow.reboot(self.ctx, a, self.ui)
                self.post(self.set_node_data, a, await otaflow.read_node(ctx, a))
        self.run("Reboot", job)

    def setok_selected(self):
        sel = self.selected()
        if not sel:
            return

        async def job(ctx):
            for a in sel:
                await otaflow.set_ok(ctx, a, self.ui)
                self.post(self.set_node_data, a, await otaflow.read_node(ctx, a))
        self.run("Set OK", job)

    # ------------------------------------------------------------ settings

    def settings(self):
        win = tk.Toplevel(self.root)
        win.title("Settings")
        win.transient(self.root)
        fields = [("PAN id (hex)", "panid"), ("Channel (11-26)", "channel"),
                  ("Border router address", "br_address"), ("osd-contiki directory", "repo")]
        vars_ = {}
        for i, (label, key) in enumerate(fields):
            ttk.Label(win, text=label).grid(row=i, column=0, sticky="w", padx=8, pady=3)
            vars_[key] = tk.StringVar(value=str(self.cfg[key]))
            ttk.Entry(win, textvariable=vars_[key], width=44).grid(row=i, column=1, padx=8, pady=3)
        ttk.Label(win, foreground="#a05000", wraplength=420, text=(
            "PAN id and channel are compiled into the images. A node updated with other values "
            "leaves the net until it is power cycled.")).grid(row=len(fields), column=0, columnspan=2, padx=8)

        def ok():
            try:
                pan = otacfg.parse_panid(vars_["panid"].get())
                ch = otacfg.parse_channel(vars_["channel"].get())
            except ValueError as e:
                messagebox.showerror("Settings", str(e), parent=win)
                return
            self.cfg.update(panid="0x%04x" % pan, channel=ch, br_address=vars_["br_address"].get().strip(),
                            repo=vars_["repo"].get().strip())
            otacfg.save(self.cfg, self.cfg_path)
            self.app_box.configure(values=otacfg.examples(self.cfg["repo"]))
            self.show_net()
            win.destroy()
        row = ttk.Frame(win)
        row.grid(row=len(fields) + 1, column=0, columnspan=2, pady=8)
        ttk.Button(row, text="Save", command=ok).pack(side="left", padx=4)
        ttk.Button(row, text="Cancel", command=win.destroy).pack(side="left", padx=4)

    def close(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.root.destroy()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="configuration file (default ~/.config/osd-ota/config.json)")
    args = ap.parse_args()
    root = tk.Tk()
    App(root, args.config)
    root.mainloop()


if __name__ == "__main__":
    main()
