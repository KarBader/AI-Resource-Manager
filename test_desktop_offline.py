# SPDX-License-Identifier: GPL-3.0-only
"""Run via ./test.sh from the project root."""
CHECK = r"""
from pathlib import Path
import sys, runpy
from unittest.mock import patch
root=Path.cwd().resolve()
def offline(event, args):
    if event.startswith("socket."):
        raise RuntimeError("Unexpected network activity")
sys.addaudithook(offline)
d=runpy.run_path("desktop.py")
W,C=d["W"],d["C"]
from ai_resource_manager import transfer_records as records, desktop_preferences as prefs
from ai_resource_manager import transfer_history, desktop_workspace
from ai_resource_manager.discovery_dialog import Browser
from ai_resource_manager.inspector_dialog import Inspector
from ai_resource_manager.settings_dialog import Settings
app=W.QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(d["STYLE"])
w=d["Window"]()
w.show()
assert d["VERSION"] in w.windowTitle()
a=d["about_dialog"](w)
assert a.findChild(W.QTabWidget).count()==2
a.reject()
def wait():
    assert w.reader.wait(10000)
    app.processEvents()
w.reload()
wait()
assert w.state and not w.state["errors"] and w.welcome.isVisible()
assert not hasattr(w,"transfer") and len(w.nav)==3 and w.choose.isVisible()
assert not transfer_history.history()[0] and prefs.load()==prefs.DEFAULTS
print("CLEAN_START=PASS")
folder=Path.home()/"Sample models"
folder.mkdir()
for i in (1,2):
    (folder/f"sample-{i:05d}-of-00002.gguf").write_bytes(b"demo")
(folder/"tiny.safetensors").write_bytes(b"demo")
(folder/"ignore.txt").touch()
(folder/"link.gguf").symlink_to(folder/"tiny.safetensors")
with patch.object(W.QFileDialog,"getExistingDirectory",return_value=str(folder)):
    w.choose.click()
    wait()
assert len(w.state["inventory"])==3 and w.table.rowCount()==2
assert w.count.text()=="2 of 2 groups"
assert any(r[1]=="2 of 2 shards" and r[3]==8 for r in w.rows)
w.search.setText("tiny")
assert w.table.rowCount()==1 and w.count.text()=="1 of 2 groups"
w.search.clear()
w.nav[1].click()
assert w.table.rowCount()==3
print("FOLDER_SHARDS_FILTER=PASS")
w.nav[2].click()
assert w.table.rowCount()==2
b=Browser(w,d["Storage"],w.state["inventory"])
b.demo.click()
b.table.item(1,0).setCheckState(C.Qt.Checked)
assert not b.space.isEnabled()
b.table.item(2,0).setCheckState(C.Qt.Checked)
assert b.space.isEnabled() and b.amount==1610612736 and not b.transfer.isEnabled()
b.reject()
i=Inspector(w)
assert i.path.count()==0 and not i.recover.isEnabled()
i.reject()
print("OFFLINE_CATALOG_AND_CONTROLS=PASS")
s=Settings(w)
s.folder.setText(str(folder))
s.reserve.setValue(17)
s.apply()
assert prefs.load()["reserve"]==17 and prefs.load()["folder"]==str(folder)
assert not records.STORE.exists()
assert all(Path(m.__file__).resolve().is_relative_to(root/"src") for n,m in list(sys.modules.items())
           if n.startswith("ai_resource_manager.") and getattr(m,"__file__",None))
assert not w.grab().isNull()
w.close()
print("ISOLATED_SETTINGS_AND_IMPORTS=PASS")
"""
if __name__ == "__main__":
    import os, subprocess, sys, tempfile
    with tempfile.TemporaryDirectory() as home:
        env = dict(HOME=home, LANG="C.UTF-8", PATH="/usr/bin:/bin", QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=home+"/config", XDG_CACHE_HOME=home+"/cache")
        subprocess.run([sys.executable, "-I", "-B", "-c", CHECK], env=env, check=True, timeout=90)
