"""Verify an opt-in chapter build receipt using only the standard library."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from chapter_theme import DEFAULT


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tool_stamp(path):
    info = path.stat()
    return [str(path.resolve()), info.st_size, info.st_mtime_ns]


def signature(args, data, fonts):
    # Exact content for materials, fonts and local rendering code. Installed tool
    # versions are identified by executable and distribution installation stamps.
    scripts = Path(__file__).resolve().parent
    files = {args.content.resolve(), DEFAULT, *fonts,
             *(scripts / name for name in ('chapter_cache.py', 'chapter_pack.py',
                                           'chapter_layout.py', 'chapter_math.py', 'chapter_theme.py'))}
    if args.theme:
        files.add(args.theme.resolve())
    for question in data['questions']:
        if 'figure' in question:
            files.add((args.content.parent / question['figure']['file']).resolve())
    executables = [sys.executable, args.math_python]
    if args.preview:
        executables.append('pdftoppm')
    runtime = []
    for exe in executables:
        resolved = shutil.which(str(exe))
        if not resolved:
            raise FileNotFoundError(exe)
        p = Path(resolved)
        runtime.append(tool_stamp(p))
        if p.name.lower() == 'pdftoppm.exe':
            runtime.extend(tool_stamp(dll) for dll in sorted(p.parent.glob('*.dll')))
            continue
        prefix = p.parent.parent if p.parent.name.lower() == 'scripts' else p.parent
        cfg = prefix / 'pyvenv.cfg'
        if cfg.is_file():
            files.add(cfg)
        packages = prefix / 'Lib/site-packages'
        runtime.extend(tool_stamp(record) for record in sorted(packages.glob('*.dist-info/RECORD')))
    config = Path(os.environ.get('MPLCONFIGDIR', str(Path.home()/'.matplotlib')))
    for p in [Path.cwd()/'matplotlibrc', config/'matplotlibrc', *config.glob('fontlist-*.json')]:
        if p.is_file():
            files.add(p.resolve())
    extra_rc = os.environ.get('MATPLOTLIBRC')
    if extra_rc:
        p = Path(extra_rc)
        if p.is_dir():
            p = p/'matplotlibrc'
        if p.is_file():
            files.add(p.resolve())
    environ = {k: v for k,v in os.environ.items() if k.startswith(('MPL', 'PYTHON', 'RL_'))
               or k in ('MATPLOTLIBRC', 'SOURCE_DATE_EPOCH', 'TZ', 'LANG', 'LC_ALL', 'FREETYPE_PROPERTIES')}
    payload = [runtime, environ, [(str(p), digest(p)) for p in sorted(files)]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def targets(args, data):
    retest = data.get('mode') == 'retest'
    sheets = len(data['sheet_pages'])
    counts = [('习题册', len(data['questions']) + (sheets if retest else 0)),
              ('解析与评分', len(data['answer_pages']))]
    if not retest:
        counts.append(('知识点公式提要', sheets))
    destinations = []
    for label, count in counts:
        stem = data['name'] + label
        destinations.append(args.out / (stem+'.pdf'))
        if args.preview:
            for page in range(1, count+1):
                destinations.append(args.preview / f'{stem}-{page:0{len(str(count))}d}.png')
    return destinations


class Receipt:
    def __init__(self, args, data, fonts):
        self.files = targets(args, data)
        self.key = signature(args, data, fonts)
        paths = [str(p.resolve()) for p in self.files]
        name = hashlib.sha256(json.dumps(paths).encode()).hexdigest()
        self.path = Path(tempfile.gettempdir())/'chapter-pack-receipts'/f'{name}.json'

    def matches(self):
        try:
            record = json.loads(self.path.read_text(encoding='utf8'))
        except (FileNotFoundError, ValueError):
            return False
        if not isinstance(record, dict) or record.get('key') != self.key:
            return False
        if not all(p.is_file() for p in self.files):
            return False
        return record.get('outputs') == [digest(p) for p in self.files]

    def save(self, staged_hashes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        contents = {'key': self.key, 'outputs': [staged_hashes[p.name] for p in self.files]}
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=self.path.parent,
                                         delete=False) as tmp:
            json.dump(contents, tmp)
        os.replace(tmp.name, self.path)
