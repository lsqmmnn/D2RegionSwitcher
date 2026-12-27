"""Isolated, offline Qt entry point exercised by source and packaged EXE."""
def run():
    import os,sys,time
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    from PySide6.QtWidgets import QApplication
    from unittest.mock import patch
    import core,window,main
    from rc_startup import Status
    from updates import UpdateUnavailable
    app=QApplication.instance() or QApplication([sys.argv[0]])
    msgs=[];links=[]
    with patch.object(core,"snapshot",side_effect=core.Snapshot),patch.object(core,"boot_status",return_value=Status(False,"not_registered")),patch.object(window.Poller,"start",return_value=None),patch.object(core,"save_cfg"),patch.object(window.QDesktopServices,"openUrl",side_effect=lambda u:links.append(u.toString())),patch.object(window.QMessageBox,"information",side_effect=lambda a,b,c:msgs.append(c)):
        w=window.MainWindow({"first_run_done":True})
        w.github_btn.click()
        if links!=["https://github.com/lsqmmnn/D2RegionSwitcher"]: return 11
        w.update_btn.click()
        end=time.monotonic()+10
        while time.monotonic()<end and not msgs:
            app.processEvents();time.sleep(.01)
        if not msgs or "正式签名发布渠道尚未启用" not in msgs[0]: return 12
        if not w.update_btn.isEnabled() or hasattr(w,"map_btn") or hasattr(w,"watch_label"): return 13
        if "game_bindings" in w.cfg: return 14
        seen=[]
        # Only Dota process may start the timer, and no pause can reach a live client.
        pauses=[]
        import local_guard
        local_guard.allow()
        w._accel_by_us=True
        with patch.object(w,"_on_idle_timeout",side_effect=lambda:pauses.append(True)), patch("dota_watch.time.monotonic") as now:
            for t in range(0,310,5):
                now.return_value=t
                w._on_proc_status({"othergame.exe","leigod.exe"})
            if pauses: return 18
            now.return_value=310;w._on_proc_status({"dota2.exe","leigod.exe"})
            for t in range(315,621,5):
                now.return_value=t;w._on_proc_status({"othergame.exe","leigod.exe"})
            if len(pauses)!=1:return 19
        with patch.object(core,"set_autostart",side_effect=lambda on:seen.append(on) or True):
            w._on_boot_toggled(True)
            end=time.monotonic()+10
            while time.monotonic()<end and w._boot_busy:
                app.processEvents();time.sleep(.01)
        if seen!=[True] or not w.t_boot.isChecked(): return 15
        tray=main.Tray(w,app);tray._rebuild()
        labels=[a.text() for a in tray.menu.actions()]
        if not any("GitHub" in t for t in labels): return 16
        if not w.grab().size().isValid(): return 17
        tray.hide()
        local_guard.cleanup()
    return 0
