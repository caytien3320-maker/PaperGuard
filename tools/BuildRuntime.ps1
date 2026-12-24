# Rebuild an application-local runtime from installed CPython distributions.
# ASCII-only for Windows PowerShell 5.1 compatibility. No downloads or installs.
[CmdletBinding()]
param(
    [string]$SourcePython = "python.exe",
    [string]$Destination = (Join-Path (Split-Path -Parent $PSScriptRoot) 'runtime'),
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
if ($SourcePython -match '^(\\\\|//)' -or $Destination -match '^(\\\\|//)') {
    throw 'Local paths are required.'
}
$destinationPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
if ($VerifyOnly) {
    $SourcePython = Join-Path $destinationPath 'python.exe'
    $action = 'check'
} else {
    $action = 'build'
}
if ($SourcePython -eq "python.exe") { $SourcePython = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
if (-not (Test-Path -LiteralPath $SourcePython -PathType Leaf)) {
    throw 'CPython 3.12 x64 was not found. Specify a trusted local interpreter with -SourcePython.'
}
$python = (Resolve-Path -LiteralPath $SourcePython).Path
$program = @'
import base64
import ctypes as ct
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import subprocess
import struct
import sys
import sysconfig
import uuid


def require(ok, message):
    if not ok:
        raise SystemExit(message)


require(sys.platform == 'win32' and sys.version_info[:2] == (3, 12)
        and sysconfig.get_platform() == 'win-amd64', 'Requires Windows x64 CPython 3.12.')
target = Path(sys.argv[1]).absolute()
source = Path(sys.executable).parent.resolve()
check_only = sys.argv[2] == 'check'
site = source / 'Lib' / 'site-packages'
manifest = target / 'runtime-manifest.json'
packages = {
    'lxml': {'lxml'}, 'pillow': {'PIL'}, 'python-docx': {'docx'},
    'pypdf': {'pypdf'}, 'pdfplumber': {'pdfplumber'}, 'reportlab': {'reportlab'},
    'pypdfium2': {'pypdfium2', 'pypdfium2_raw', 'pypdfium2_cfg'}, 'xlsxwriter': {'xlsxwriter'},
    'pdfminer.six': {'pdfminer'}, 'cryptography': {'cryptography'},
    'cffi': {'cffi', '_cffi_backend.cp312-win_amd64.pyd'},
    'charset-normalizer': {'charset_normalizer'}, 'pycparser': {'pycparser'},
    'typing_extensions': {'typing_extensions.py'},
}
native = '''
_asyncio.pyd _bz2.pyd _ctypes.pyd _decimal.pyd _elementtree.pyd _hashlib.pyd
_lzma.pyd _multiprocessing.pyd _overlapped.pyd _queue.pyd _socket.pyd
_sqlite3.pyd _ssl.pyd _uuid.pyd _wmi.pyd _zoneinfo.pyd libcrypto-3-x64.dll
libffi-8.dll libssl-3-x64.dll pyexpat.pyd select.pyd sqlite3.dll unicodedata.pyd
winsound.pyd zlib1.dll
'''.split()
omit = {'__pycache__', 'site-packages', 'idlelib', 'tkinter', 'turtledemo',
        'ensurepip', 'venv', 'lib2to3', '__phello__', 'msilib', 'turtle.py',
        'test', 'tests', 'pydoc_data'}


def normal(name):
    return name.lower().replace('_', '-').replace('.', '-')


def physical(p):
    return not (p.is_symlink() or p.is_junction())


def checksum(p):
    with p.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def local_signature(path, recorded_length):
    # Some installed Windows extensions are code-signed after wheel creation.
    # Accept this case only with a matching PE boundary and a trusted embedded
    # signature. WinVerifyTrust uses cached trust data only, without network I/O.
    if path.suffix.lower() not in ('.dll', '.pyd') or not recorded_length:
        return False
    raw = path.read_bytes()
    if raw[:2] != b'MZ' or len(raw) <= recorded_length:
        return False
    pe = struct.unpack_from('<I', raw, 60)[0]
    if raw[pe:pe+4] != b'PE\0\0' or raw[pe+24:pe+26] != b'\x0b\x02':
        return False
    off, size = struct.unpack_from('<II', raw, pe + 24 + 112 + 4 * 8)
    if off != recorded_length or off + size != len(raw):
        return False
    u, ptr = ct.c_uint32, ct.c_void_p
    class FileInfo(ct.Structure):
        _fields_ = [('size', u), ('path', ct.c_wchar_p), ('handle', ptr), ('subject', ptr)]
    class TrustData(ct.Structure):
        _fields_ = [('size', u), ('policy', ptr), ('client', ptr), ('ui', u),
                    ('revoke', u), ('choice', u), ('file', ct.POINTER(FileInfo)),
                    ('state', u), ('handle', ptr), ('url', ptr), ('flags', u),
                    ('context', u), ('settings', ptr)]
    file = FileInfo(ct.sizeof(FileInfo), str(path), None, None)
    data = TrustData(ct.sizeof(TrustData), None, None, 2, 0, 1, ct.pointer(file),
                     0, None, None, 0x1000 | 0x10, 0, None)
    action = ct.create_string_buffer(uuid.UUID('00aac56b-cd44-11d0-8cc2-00c04fc295ee').bytes_le)
    verify = ct.WinDLL('wintrust.dll').WinVerifyTrust
    verify.argtypes = (ptr, ptr, ct.POINTER(TrustData))
    verify.restype = ct.c_int32
    return verify(ct.c_void_p(-1), action, ct.byref(data)) == 0


def select_files():
    selected = {}
    versions = {}
    signed = []

    def add(p, expected=None, original_size=None):
        rel = p.relative_to(source)
        require('..' not in rel.parts and p.is_file() and physical(p) and
                p.resolve() == p, 'Missing or redirected dependency: ' + str(rel))
        require(rel not in selected, 'Duplicate runtime member: ' + str(rel))
        if expected is not None:
            require(expected.mode == 'sha256', 'Unexpected RECORD digest for ' + str(rel))
            actual = base64.urlsafe_b64encode(bytes.fromhex(checksum(p))).decode().rstrip('=')
            if actual != expected.value:
                require(local_signature(p, original_size),
                        'Unverified installed file differs from RECORD: ' + str(rel))
                signed.append(rel.as_posix())
        selected[rel] = p

    for name in ('python.exe', 'python3.dll', 'python312.dll', 'LICENSE.txt'):
        add(source / name)
    for name in native:
        add(source / 'DLLs' / name)
    for base, dirs, filenames in os.walk(source / 'Lib', followlinks=False):
        dirs[:] = [d for d in dirs if d not in omit and physical(Path(base) / d)]
        for file in filenames:
            if file.endswith('.py') and file not in omit and file not in ('sitecustomize.py','usercustomize.py'):
                add(Path(base) / file)
    installed = {normal(d.name): d for d in metadata.distributions(path=[str(site)]) if d.name}
    for name, roots in packages.items():
        dist = installed.get(normal(name))
        require(dist is not None and dist.files, 'Missing local package or RECORD: ' + name)
        versions[name] = dist.version
        info = normal(name).replace('-', '_') + '-' + dist.version + '.dist-info'
        notices = []
        found = set()
        for item in dist.files:
            rel = Path(str(item))
            if (rel.is_absolute() or '..' in rel.parts or '__pycache__' in rel.parts
                    or rel.suffix.lower() in ('.pyc', '.pyo', '.pth', '.exe')
                    or rel.name in ('direct_url.json', 'INSTALLER', 'REQUESTED')):
                continue
            if rel.as_posix().startswith('lxml/isoschematron/'):
                continue
            if rel.as_posix().startswith('reportlab/fonts/') and rel.name not in {
                    'Vera.ttf','VeraBd.ttf','VeraBI.ttf','VeraIt.ttf','bitstream-vera-license.txt','00readme.txt'}:
                continue
            top = rel.parts[0]
            if top.lower() == info.lower():
                if 'licen' in str(rel).lower() or 'notice' in rel.name.lower():
                    notices.append(str(rel))
            elif top in roots:
                found.add(top)
                if 'tests' in rel.parts or 'test' in rel.parts:
                    continue
                if top == 'reportlab' and 'fonts' in rel.parts and rel.name.startswith('DarkGarden'):
                    continue
            else:
                continue
            add(site / rel, item.hash, item.size)
        require(notices, 'No installed license file for ' + name)
        require(found == roots, 'Missing required modules for ' + name)
    return selected, versions, signed


require(not target.drive.startswith('\\\\') and
        all(physical(p) for p in [target, *target.parents]), 'Use a local directory without links.')
if not check_only:
    require(not target.exists(), 'Destination already exists. Choose a new directory.')
    require(not target.is_relative_to(source), 'Output cannot be under the source interpreter.')
    files, versions, signed = select_files()
    target.mkdir(parents=True, exist_ok=False)
    for rel, src in files.items():
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        with src.open('rb') as reader, dst.open('xb') as writer:
            while chunk := reader.read(1024 * 1024):
                writer.write(chunk)
    with (target / 'python312._pth').open('x', encoding='ascii') as stream:
        stream.write('.\nDLLs\nLib\nLib\\site-packages\n')
    records = {p.relative_to(target).as_posix(): checksum(p)
               for p in sorted(target.rglob('*')) if p.is_file()}
    inventory = {'python': sys.version.split()[0], 'packages': versions,
                 'offline_trusted_signed_extensions': signed,
                 'selection': 'CPython subset with application-local paths, no installer, '
                              'Tk, external scripts, package tools, or bytecode caches.',
                 'sha256': records}
    with manifest.open('x', encoding='utf-8') as stream:
        json.dump(inventory, stream, indent=2, sort_keys=True)
else:
    inventory = json.loads(manifest.read_text(encoding='utf-8'))
    records = inventory['sha256']
    require(inventory['python'] == sys.version.split()[0], 'Different Python version.')

measured = {}
total = 0
for path in target.rglob('*'):
    require(physical(path), 'Linked file or directory in runtime.')
    if path.is_file():
        total += path.stat().st_size
        if path != manifest:
            measured[path.relative_to(target).as_posix()] = checksum(path)
require(measured == records, 'The runtime file list or a file checksum has changed.')
probe = r"""
import sys, io, json, zipfile
from pathlib import Path
from importlib import metadata
from lxml import etree
from PIL import Image
from docx import Document
from reportlab.pdfgen import canvas
import cffi, _cffi_backend, cryptography, pycparser, typing_extensions, charset_normalizer
import pdfplumber, pdfminer, pypdfium2, pypdf, xlsxwriter
root = Path(sys.executable).resolve().parent
assert sys.flags.isolated and sys.dont_write_bytecode and sys.flags.utf8_mode
assert all(Path(p).resolve().is_relative_to(root) for p in sys.path), sys.path
inventory = json.loads((root / 'runtime-manifest.json').read_text(encoding='utf-8'))
for package, version in inventory['packages'].items():
    assert metadata.version(package) == version, package
im = io.BytesIO()
Image.new('RGB',(60,30),'white').save(im,format='PNG')
im.seek(0)
doc = Document()
doc.add_paragraph('offline test')
doc.add_picture(im)
docfile = io.BytesIO()
doc.save(docfile)
docfile.seek(0)
assert Document(docfile).paragraphs[0].text == 'offline test'
pdf = io.BytesIO()
c = canvas.Canvas(pdf, pagesize=(120,100))
c.drawString(8,50,'PaperGuard')
c.save()
buf = pdf.getvalue()
assert 'PaperGuard' in pypdf.PdfReader(io.BytesIO(buf)).pages[0].extract_text()
with pdfplumber.open(io.BytesIO(buf)) as pages:
    assert 'PaperGuard' in pages.pages[0].extract_text()
with pypdfium2.PdfDocument(buf) as pages:
    image = pages[0].render(scale=1).to_pil()
    assert image.size == (120,100)
workbook = io.BytesIO()
with xlsxwriter.Workbook(workbook, {'in_memory':True}) as book:
    book.add_worksheet().write(0,0,'test')
with zipfile.ZipFile(workbook) as data:
    assert etree.fromstring(data.read('xl/workbook.xml')).tag.endswith('workbook')
for mod in list(sys.modules.values()):
    where = getattr(mod,'__file__',None)
    if where and not where.startswith('<'):
        assert Path(where).resolve().is_relative_to(root), where
print('PASS: isolated imports, PNG, DOCX, PDF writing/text extraction/rendering and XLSX.')
"""
env = {k: v for k, v in os.environ.items()
       if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','PATHEXT'}}
env['PATH'] = str(Path(os.environ['SystemRoot']) / 'System32')
subprocess.run([str(target / 'python.exe'), '-I','-B','-X','utf8','-'],
               input=probe, text=True, encoding='utf-8', cwd=target, env=env, check=True)
print('PASS: %d files, %.2f MiB, %s' % (len(records)+1, total / 1048576, target))
'@
$program | & $python -I -B -S -X utf8 - $destinationPath $action
if ($LASTEXITCODE -ne 0) {
    throw "Runtime $action failed with exit code $LASTEXITCODE. Existing destinations are never removed."
}
