"""Assemble the two Windows editions from an audited tree. No download, registry or Git access."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

ROOT=Path(__file__).resolve().parents[1]
VER="1.2.0"
EXAMPLES=("单栏原稿.docx","双栏样刊.pdf","合成论文.docx","示例模板.docx","submission.docx","submission.pdf")

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def put(src,target):
    if not src.is_file() or src.is_symlink() or target.exists():
        raise ValueError(f"Invalid file {src.name}")
    target.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(src,target)

def bundle_files(dest, runtime):
    if runtime is not None:copy_local_runtime(dest,runtime)
    for p in (ROOT/"core").glob("*.py"):put(p,dest/"core"/p.name)
    for f in EXAMPLES:put(ROOT/"examples"/f,dest/"examples"/f)
    for f in ("NOTICE.md","requirements.txt"):put(ROOT/f,dest/f)
    if runtime:
        extra=runtime.parent/"notice-kit"
        put(extra/"THIRD_PARTY.md",dest/"THIRD_PARTY.md")
        for p in (extra/"licenses").rglob("*"):
            if p.is_file():put(p,dest/p.relative_to(extra))
    put(ROOT/"tools/JournalSources.md",dest/"tools/JournalSources.md")

def copy_local_runtime(dest,runtime):
    data=json.loads((runtime/"runtime-manifest.json").read_text("utf-8"))
    for rel, digest in data['sha256'].items():
        p=runtime/rel
        if not p.resolve().is_relative_to(runtime) or sha(p)!=digest:
            raise ValueError("Runtime verification failed")
        put(p, dest/"runtime"/rel)
    put(runtime/"runtime-manifest.json", dest/"runtime/runtime-manifest.json")

def assemble(folder, runtime, kind):
    dest=folder/("PaperGuard-"+kind)
    dest.mkdir()
    put(ROOT/"tools/Verify.ps1",dest/"Verify.ps1")
    if runtime is None:
        put(ROOT/"Setup.exe",dest/"Setup.exe")
        put(ROOT/"runtime-lock.json",dest/"runtime-lock.json")
    put(ROOT/"docs"/(kind+".md"),dest/"README.md")
    if kind=="Desktop":
        bundle_files(dest,runtime)
        put(ROOT/"PaperGuard.exe",dest/"PaperGuard.exe")
        for name in ("FetchGuide.py","PublicLookup.py","PublicLookup.md","ExportPdf.ps1","BlindCopy.py",
                     "BlindCopy.md","Bibliography.py","Bibliography.md","Panels.py","Panels.md",
                     "LocalReview.py","LocalReview.md","TeXLayout.py","TeXLayout.md"):
            put(ROOT/"tools"/name,dest/"tools"/name)
    else:
        put(ROOT/"Install-Skills.ps1",dest/"Install-Skills.ps1")
        names=sorted(p.name for p in (ROOT/"skills").glob("paper-*") if p.is_dir())
        if len(names)!=19:raise ValueError("Expected all 19 skills")
        for name in names:
            for leaf in ("SKILL.md","scripts/run.ps1"):
                put(ROOT/"skills"/name/leaf,dest/"skills"/name/leaf)
        engine=Path("skills/paper-guard/scripts/engine")
        for f in ("console.py","test_console.py"):put(ROOT/engine/f,dest/engine/f)
        bundle_files(dest/engine,runtime)
    files=[dict(path=p.relative_to(dest).as_posix(),sha256=sha(p))
           for p in sorted(dest.rglob("*")) if p.is_file()]
    manifest=dict(app="PaperGuard",version=VER,edition=kind,mode="offline" if runtime else "setup",files=files)
    (dest/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=1),encoding="utf-8")
    suffix="-Offline" if runtime else ""
    out=folder/f"PaperGuard-{kind}-v{VER}-Windows-x64{suffix}.zip"
    with zipfile.ZipFile(out,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for p in sorted(dest.rglob("*")):
            if p.is_file():z.write(p,p.relative_to(folder).as_posix())
    with zipfile.ZipFile(out) as z:
        if z.testzip() or len(z.namelist())!=len(files)+1:raise ValueError("Archive validation failed")
    print(kind,len(files),"files",out.stat().st_size,"bytes")
    return out

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--runtime",type=Path,help="Private offline build only. Requires notice-kit/ alongside the runtime.")
    args=cli.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    archives=[assemble(args.out,args.runtime.resolve() if args.runtime else None,k) for k in ("Desktop","Skills")]
    (args.out/"SHA256SUMS.txt").write_text("".join(f"{sha(p)}  {p.name}\n" for p in archives),encoding="ascii")
if __name__=="__main__":
    main()
