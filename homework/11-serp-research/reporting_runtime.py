"""Run the local spreadsheet builder using the configured bundled runtime only."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path


def export_xlsx(tables,output):
    root=Path(__file__).resolve().parents[2]
    cfg=json.loads((root/'configs/reporting/runtime.json').read_text(encoding='utf-8'))
    work=Path(cfg['work_directory']).resolve()
    if not work.is_relative_to(root/'tmp'):
        raise ValueError('Reporting work directory must remain inside project tmp')
    node=Path(cfg['node_executable'])
    if not node.is_file() or not (work/'node_modules').is_dir():
        raise RuntimeError('Bundled spreadsheet runtime/junction unavailable')
    source=Path(__file__).parent/'export_xlsx.mjs'
    builder=work/'export_xlsx.mjs'
    work.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(source,builder)
    assert hashlib.sha256(builder.read_bytes()).hexdigest()==hashlib.sha256(source.read_bytes()).hexdigest()
    result=subprocess.run([str(node),str(builder),str(Path(tables).resolve()),str(Path(output).resolve())],
                          cwd=work,capture_output=True,text=True,encoding='utf-8',timeout=120)
    if result.returncode:
        raise RuntimeError('XLSX export failed: '+result.stderr[-1800:])
