"""Assembles the single-file dashboard: template + engine + model snapshot."""
import pathlib
snap = pathlib.Path("artifacts/snapshot.json").read_text()
tpl = pathlib.Path("frontend/dashboard_template.html").read_text()
eng = pathlib.Path("frontend/engine.js").read_text()
out = tpl.replace("__ENGINE__", eng).replace("__FLOWIQ_DATA__", snap)
pathlib.Path("artifacts/FlowIQ_Command_Center.html").write_text(out)
print(f"Built artifacts/FlowIQ_Command_Center.html ({len(out)//1024} KB, offline, zero dependencies)")
