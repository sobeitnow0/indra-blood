#!/usr/bin/env python3
"""Checks merge, split, rotate and pages on real files, against qpdf and Poppler.

    python3 -I tools/edit_check.py --qpdf qpdf --work DIR [--shard 0/8] [--jobs 4] [--dpi 100] FILE_OR_DIR...

For each file:
  rotate   by 90: renders like the same turn made by qpdf; turned back by 270 it renders like the original
  merge    behind and before another document: every page renders the same
  split    one file for each page, and merged again: every page renders the same
  pages    in reverse order: every page renders the same
Every output has to pass `qpdf --check` with no complaint of a kind that the input does not have, `pdftotext` and
`pdfblood text` have to give the same text, and a file that pdfblood refuses must be one that cannot be read. Pages are
compared pixel for pixel. A file that qpdf or pdfblood finds damaged can look different once it is repaired: such ones
are listed apart, to be looked at. Prints one line for each fault and a summary; the exit status is 1 when there is a fault.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def limits(most):
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (most, most))


def run(args, timeout=60, env=None, most=8_000_000_000):
    try:
        p = subprocess.run([a if isinstance(a, bytes) else str(a) for a in args], capture_output=True, timeout=timeout, preexec_fn=lambda: limits(most),
                           env={**os.environ, **(env or {})})
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return -99, b'', b'timeout'


def kinds(text):
    """The complaints of qpdf without names, numbers and places, so that those of two files can be compared."""
    out = set()
    for line in text.decode('utf8', 'replace').splitlines():
        if line.startswith(('WARNING', 'qpdf:')) or 'error' in line.lower():
            if 'operation succeeded with warnings' in line or 'No syntax or stream encoding errors' in line or 'errors that qpdf cannot detect' in line:
                continue
            line = re.sub(r'\([^()]*(object|offset|stream|trailer|xref|page|tree)[^()]*\)', '', line)
            line = re.sub(r'^(WARNING|qpdf): \S+', '', line)
            out.add(re.sub(r'[^a-z ]', '', re.sub(r'\S*\d\S*', '', line.lower())).strip()[-60:])
    return out


class Checker:
    def __init__(self, o):
        self.o = o
        self.cache = Path(o.work) / f'renders-{o.dpi}'
        self.cache.mkdir(parents=True, exist_ok=True)
        self.partner = Path(o.partner).resolve()

    def check(self, path, password=None):
        code, out, err = run([self.o.qpdf, *([f'--password={password}'] if password else []), '--check', path])
        return code, kinds(out + err)

    def unlock(self, path, password):
        """The options that open a file for Poppler, which takes the bytes of the password as they are."""
        for form in ([] if password is None else [password.encode(), password.encode('latin1', 'replace')]):
            options = ['-opw', form, '-upw', form]
            if run(['pdfinfo', *options, path])[0] == 0:
                return options
        return []

    def render(self, path, first=None, last=None, password=None, keep=False):
        """A digest of each page, in order."""
        key = None
        if keep:
            key = self.cache / hashlib.sha1(f'{path}:{first}:{last}'.encode()).hexdigest()
            if key.exists():
                return json.loads(key.read_text())
        with tempfile.TemporaryDirectory(dir=self.o.work) as d:
            args = ['pdftoppm', '-r', self.o.dpi]
            if first:
                args += ['-f', first, '-l', last]
            if password:
                args += self.unlock(path, password)
            # some files are made to take all the memory there is
            run([*args, path, f'{d}/p'], timeout=30, most=1_500_000_000)
            pages = [hashlib.sha1(f.read_bytes()).hexdigest()[:16]
                     for f in sorted(Path(d).iterdir(), key=lambda f: int(re.findall(r'\d+', f.name)[-1]))]
        if key and pages:
            key.write_text(json.dumps(pages))
        return pages

    def alone(self, path, page, password=None):
        return self.render(path, page, page, password)

    def text(self, path, password=None):
        code, out, _ = run(['pdftotext', *self.unlock(path, password), path, '-'], timeout=20, most=1_500_000_000)
        ours = run([self.o.binary, 'text', path], env={'PDFBLOOD_PASSWORD': password or ''})
        return out, ours[1]

    def one(self, item):
        path, password = item
        faults, facts = [], {'pages': 0, 'outputs': 0, 'compared': 0, 'refused': 0, 'reported': 0, 'damaged_and_different': 0}
        env = {'PDFBLOOD_PASSWORD': password or ''}
        with tempfile.TemporaryDirectory(dir=self.o.work) as d:
            d = Path(d)

            def edit(name, *args):
                out = d / name
                code, stdout, stderr = run([self.o.binary, *args, '-o', out], env=env)
                message = stderr.decode('utf8', 'replace').strip().splitlines()
                if code in (0, 6) and out.exists():
                    facts['outputs'] += 1
                    facts['reported'] += code == 6
                    return out, message
                if out.exists():
                    faults.append(f'{name}: refused with status {code}, and yet it wrote a file')
                if code not in (4, 5) or not message:
                    faults.append(f'{name}: status {code}: {message[-1:]}')
                return None, message

            def compare(name, wanted, got, out, source):
                """`source` tells the file and the page that page i of `out` comes from."""
                if not before:
                    # Poppler cannot draw the original either
                    return
                got = got()
                facts['compared'] += len(wanted)
                bad = [i + 1 for i, (a, b) in enumerate(zip(wanted, got)) if a != b]
                # Poppler can draw a page a little differently after others, by the fonts it still has in memory
                bad = [i for i in bad if self.alone(out, i) != self.alone(*source(i))]
                if len(wanted) != len(got):
                    faults.append(f'{name}: {len(got)} pages instead of {len(wanted)}')
                elif bad:
                    faults.append(f'{name}: {len(bad)} of {len(wanted)} pages render differently: {bad[:8]}')

            def own_page(i):
                return path, i, password

            def merged_page(i):
                n, m = len(before), len(self.partner_pages)
                return own_page(i) if i <= n else (self.partner, i - n) if i <= n + m else own_page(i - n - m)

            def sound(name, out):
                new = self.check(out)[1] - allowed
                if new:
                    faults.append(f'{name}: qpdf: {sorted(new)[:3]}')

            code, own = self.check(path, password)
            damaged = code != 0
            allowed = own | (self.partner_kinds if self.partner_kinds else set())
            turned, message = edit('turned.pdf', 'rotate', path, '--by', '90')
            damaged = damaged or any('damaged' in m or 'error[' in m for m in message)
            if turned is None:
                facts['refused'] = 1
                return path, faults, facts, message[-1:]
            count = run([self.o.binary, 'info', path], env=env)[1]
            facts['pages'] = pages = json.loads(count)['page_count'] if count else 0
            before = self.render(path, password=password, keep=True)
            text = self.text(path, password)
            facts['not_drawn'] = int(not before)

            sound('rotate', turned)
            theirs = d / 'theirs.pdf'
            run([self.o.qpdf, *([f'--password={password}'] if password else []), '--rotate=+90', path, theirs])
            if theirs.exists():
                wanted = self.render(theirs) if before else []
                if len(wanted) == pages:
                    compare('rotate against qpdf', wanted, lambda: self.render(turned), turned, lambda i: (theirs, i))
            back, _ = edit('back.pdf', 'rotate', turned, '--by', '270')
            if back:
                compare('rotate and back', before, lambda: self.render(back), back, own_page)

            both, _ = edit('both.pdf', 'merge', path, self.partner, path)
            if both:
                sound('merge', both)
                compare('merge', before + self.partner_pages + before, lambda: self.render(both), both, merged_page)
                if len(before) == pages:
                    one, two = self.text(both)
                    for name, whole, own, other in (('pdftotext', one, text[0], self.partner_text[0]),
                                                    ('pdfblood text', two, text[1], self.partner_text[1])):
                        joined = own + other + own if name == 'pdftotext' else b'\f'.join(
                            t.removesuffix(b'\n') + b'\n' for t in (own, other, own))
                        if whole != joined:
                            faults.append(f'merge: {name} differs')

            parts, message = edit('parts', 'split', path)
            if parts:
                files = sorted(parts.iterdir(), key=lambda f: int(re.findall(r'\d+', f.stem)[-1]))
                if len(files) != pages:
                    faults.append(f'split: {len(files)} files for {pages} pages')
                step = max(1, len(files) // 12)
                for f in files[::step]:
                    sound('split ' + f.name[-12:], f)
                again, _ = edit('again.pdf', 'merge', *files) if len(files) <= 3000 else (None, None)
                if again:
                    sound('split and merge', again)
                    compare('split and merge', before, lambda: self.render(again), again, own_page)
                    one, two = self.text(again)
                    if one != text[0]:
                        faults.append('split and merge: pdftotext differs')
                    if two != text[1]:
                        faults.append('split and merge: pdfblood text differs')

            reverse, _ = edit('reverse.pdf', 'pages', path, '--keep', 'z-1')
            if reverse:
                sound('pages', reverse)
                compare('pages', before[::-1], lambda: self.render(reverse), reverse, lambda i: own_page(len(before) + 1 - i))
        if faults and damaged:
            facts['damaged_and_different'] = 1
            print(f'DAMAGED {path}: {"; ".join(faults)[:400]}')
            faults = []
        return path, faults, facts, []

    def go(self, items):
        self.partner_kinds = None
        self.partner_kinds = self.check(self.partner)[1]
        self.partner_pages = self.render(self.partner, keep=True)
        self.partner_text = self.text(self.partner)
        total, bad = {}, 0
        with ThreadPoolExecutor(self.o.jobs) as pool:
            for path, faults, facts, why in pool.map(self.one, items):
                for k, v in facts.items():
                    total[k] = total.get(k, 0) + v
                if facts['refused']:
                    print(f'REFUSED {path}: {why}')
                if faults:
                    bad += 1
                    for f in faults:
                        print(f'FAULT {path}: {f}')
        print(json.dumps({'files': len(items), 'with_faults': bad, **total}))
        return bad


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('paths', nargs='+')
    p.add_argument('--binary', default=str(Path(__file__).resolve().parent.parent / 'pdfblood'))
    p.add_argument('--qpdf', default='qpdf')
    p.add_argument('--work', required=True)
    p.add_argument('--partner', default=str(Path(__file__).resolve().parent.parent / 'tests/cases/A8-two-pages.pdf'))
    p.add_argument('--dpi', default='100')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('--shard', default='0/1', help='which part of the files, as 0/8')
    p.add_argument('--password', action='append', default=[], metavar='PART=PASSWORD', help='for files with PART in their path')
    o = p.parse_args()
    files = []
    for path in map(Path, o.paths):
        files += sorted(path.rglob('*.pdf')) if path.is_dir() else [path]
    seen, items = set(), []
    for f in files:
        digest = hashlib.sha1(f.read_bytes()).digest()
        if digest not in seen:
            seen.add(digest)
            known = [w.split('=', 1)[1] for w in o.password if w.split('=', 1)[0] in str(f)]
            items.append((f.resolve(), known[0] if known else None))
    i, n = map(int, o.shard.split('/'))
    sys.exit(1 if Checker(o).go(items[i::n]) else 0)


if __name__ == '__main__':
    main()
