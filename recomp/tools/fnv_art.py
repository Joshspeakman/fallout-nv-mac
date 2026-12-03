#!/usr/bin/env python3
"""fnv_art.py <game folder> <out folder> [--store]: the launch window's art from the player's own Fallout: New Vegas
archives (the main menu's title and the loading screen's desk), decoded from DDS (DXT1/3/5 or 32-bit) to title.png and
backdrop.png; the backdrop's slides (scene-<n>.jpg: the roadside billboards of the loading screens, the endings' slides,
frames of the intro with ffmpeg), the portrait (portrait.jpg: the Courier walking off down the road) and the add-ons'
cards (card-<id>.jpg), converted with macOS's own sips. With --store, Steam's logo and screenshots (store-*.jpg/png) and
LaunchBox's box front and key art (box-front.jpg, keyart.jpg). Nothing from the game is stored in the project;
install.sh runs this into the data folder."""
import os, shutil, struct, subprocess, sys, tempfile, urllib.request, zlib

TITLE = 'textures\\interface\\main\\main_title.dds'
DESK = 'textures\\interface\\loading\\loading_desktop01.dds'


def read_bsa_files(path, wanted):
    """{name: bytes} for the files (lower-case archive paths) in a Fallout NV (version 104) BSA"""
    out = {}
    with open(path, 'rb') as f:
        magic, ver, off, aflags, nfold, nfile, foldlen, filelen, fflags = struct.unpack('<4sIIIIIIII', f.read(36))
        if magic != b'BSA\0' or ver != 104:
            return out
        f.seek(off)
        folders = [struct.unpack('<QII', f.read(16)) for _ in range(nfold)]
        entries = []
        for _, count, _ in folders:
            n = f.read(1)[0]
            folder = f.read(n).rstrip(b'\0').decode('latin1')
            for _ in range(count):
                _, size, o = struct.unpack('<QII', f.read(16))
                entries.append((folder, size, o))
        names = f.read(filelen).split(b'\0')
        for (folder, size, o), name in zip(entries, names):
            full = (folder + '\\' + name.decode('latin1')).lower()
            if full not in wanted:
                continue
            comp = bool(aflags & 4) != bool(size & 0x40000000)
            size &= 0x3fffffff
            f.seek(o)
            b = f.read(size)
            if aflags & 0x100:
                b = b[1 + b[0]:]
            out[full] = zlib.decompress(b[4:]) if comp else b
    return out


def rgb565(c):
    return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def color_block(b):
    c0, c1, bits = struct.unpack_from('<HHI', b)
    p0, p1 = rgb565(c0), rgb565(c1)
    if c0 > c1:
        pal = [p0 + (255,), p1 + (255,), tuple((2 * a + c) // 3 for a, c in zip(p0, p1)) + (255,), tuple((a + 2 * c) // 3 for a, c in zip(p0, p1)) + (255,)]
    else:
        pal = [p0 + (255,), p1 + (255,), tuple((a + c) // 2 for a, c in zip(p0, p1)) + (255,), (0, 0, 0, 0)]
    return [pal[(bits >> (2 * k)) & 3] for k in range(16)]


def alpha5(b):
    a0, a1 = b[0], b[1]
    bits = int.from_bytes(b[2:8], 'little')
    pal = [a0, a1] + ([((6 - k) * a0 + (k + 1) * a1) // 7 for k in range(6)] if a0 > a1 else [((4 - k) * a0 + (k + 1) * a1) // 5 for k in range(4)] + [0, 255])
    return [pal[(bits >> (3 * k)) & 7] for k in range(16)]


def decode_dds(d):
    """(width, height, rows of RGBA tuples) for a DDS's top level"""
    h, w = struct.unpack_from('<II', d, 12)
    fourcc = d[84:88]
    data = d[128:]
    px = [[(0, 0, 0, 255)] * w for _ in range(h)]
    if fourcc in (b'DXT1', b'DXT3', b'DXT5'):
        bs = 8 if fourcc == b'DXT1' else 16
        o = 0
        for by in range(0, h, 4):
            for bx in range(0, w, 4):
                blk = data[o:o + bs]
                o += bs
                if fourcc == b'DXT1':
                    cols = color_block(blk)
                else:
                    cols = color_block(blk[8:])
                    if fourcc == b'DXT3':
                        al = [((int.from_bytes(blk[:8], 'little') >> (4 * k)) & 15) * 17 for k in range(16)]
                    else:
                        al = alpha5(blk[:8])
                    cols = [c[:3] + (a,) for c, a in zip(cols, al)]
                for k in range(16):
                    y, x = by + k // 4, bx + k % 4
                    if y < h and x < w:
                        px[y][x] = cols[k]
    else:                                                  # uncompressed 32-bit BGRA
        for y in range(h):
            for x in range(w):
                b, g, r, a = data[4 * (y * w + x):4 * (y * w + x) + 4]
                px[y][x] = (r, g, b, a)
    return w, h, px


def write_png(path, rows):
    h, w = len(rows), len(rows[0])
    raw = b''.join(b'\0' + bytes(v for p in r for v in p) for r in rows)

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) +
                           chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


# the slides, in order: (archive path under textures\\interface\\, crop the slide's rounded TV frame)
SLIDES = [('loading\\loading_billboard04.dds', 0), ('endgame\\endscrn_cr10.dds', 1), ('intro:34', 0), ('loading\\loading_billboard02.dds', 0),
          ('endgame\\endscrn_cr07.dds', 1), ('endgame\\endscrn_bs02.dds', 1), ('intro:68', 0), ('loading\\loading_building01.dds', 0),
          ('endgame\\endscrn_kg04.dds', 1), ('intro:153', 0), ('endgame\\endscrn_cr06.dds', 1), ('loading\\loading_billboard07.dds', 0),
          ('endgame\\endscrn_wn02.dds', 1), ('intro:204', 0), ('endgame\\endscrn_bm03.dds', 1), ('loading\\loading_billboard09.dds', 0)]
PORTRAIT = 'endgame\\endscrn_wn01.dds'
CARDS = {'dm': 'nvdlc01\\interface\\endgame\\nvdlc01_eg_finale.dds', 'hh': 'nvdlc02\\interface\\endgame\\nvdlc02_endingslide_joshua.dds',
         'owb': 'nvdlc03\\interface\\endgame\\nvdlc03_endingslide_dome.dds', 'lr': 'nvdlc04\\interface\\endgame\\nvdlc04_endingslide_enddividevista.dds'}
STEAM = 'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/22380/'
STORE = {'box-front.jpg': 'https://images.launchbox-app.com/4664d3a6-c0e2-4a58-8f6e-6b3839dc3212.jpg',   # LaunchBox: the box's front, 1600x2366
         'keyart.jpg': 'https://images.launchbox-app.com/f843b0c3-d478-4d8f-be3c-7c9185fca50c.jpg',      # and the key art whole, 3840x2160
         'store-logo.png': 'logo.png',
         'store-shot-1.jpg': 'ss_62f8d0b006935ff6de7fe276f713e7d15e579bc9.1920x1080.jpg', 'store-shot-2.jpg': 'ss_ec8a28942fcb5cb15718f949ab81124932a5084d.1920x1080.jpg',
         'store-shot-3.jpg': 'ss_f703adcb9aa1d718a39288adf7d2e1b4dc0e568a.1920x1080.jpg', 'store-shot-4.jpg': 'ss_e05e3697347c076d3382188bcf883339cf6144d5.1920x1080.jpg'}


def tool(name):
    return shutil.which(name) or next((p for p in ('/opt/homebrew/bin/' + name, '/usr/local/bin/' + name, '/usr/bin/' + name) if os.path.exists(p)), None)


def pictures(game, out):
    """the slides, the portrait and the cards: DDS out of the archives, turned into JPEG by sips (ImageIO reads DDS)"""
    sips, ffmpeg = tool('sips'), tool('ffmpeg')
    if not sips: return
    data = os.path.join(game, 'Data')
    full = lambda p: ('textures\\interface\\' + p if not p.startswith('nvdlc') else 'textures\\' + p).lower()
    wanted = {full(p) for p, _ in SLIDES if not p.startswith('intro:')} | {full(PORTRAIT)} | {full(p) for p in CARDS.values()}
    found = {}
    for bsa in sorted(os.listdir(data)):
        if bsa.lower().endswith('.bsa'): found.update(read_bsa_files(os.path.join(data, bsa), wanted))
    tmp = tempfile.mkdtemp(prefix='fnvart.')
    def convert(name, dest, crop):
        if os.path.exists(dest) or full(name) not in found: return
        src = os.path.join(tmp, 'x.dds'); open(src, 'wb').write(found[full(name)])
        if subprocess.run([sips, '-s', 'format', 'jpeg', '-s', 'formatOptions', '92', src, '--out', dest + '.part.jpg'], capture_output=True).returncode: return
        if crop:    # the endings' slides sit in a rounded TV frame: the middle of the picture
            w, h = 1024, 512
            r = subprocess.run([sips, '-g', 'pixelWidth', '-g', 'pixelHeight', dest + '.part.jpg'], capture_output=True, text=True).stdout.split()
            try: w, h = int(r[r.index('pixelWidth:') + 1]), int(r[r.index('pixelHeight:') + 1])
            except (ValueError, IndexError): pass
            subprocess.run([sips, '-c', str(int(h * 0.80)), str(int(w * 0.86)), dest + '.part.jpg'], capture_output=True)
        os.replace(dest + '.part.jpg', dest)
    try:
        intro = os.path.join(data, 'Video', 'FNVIntro.bik')
        for k, (name, crop) in enumerate(SLIDES):
            dest = os.path.join(out, 'scene-%d.jpg' % (k + 1))
            if name.startswith('intro:'):
                if ffmpeg and os.path.exists(intro) and not os.path.exists(dest):
                    subprocess.run([ffmpeg, '-v', 'error', '-y', '-ss', name[6:], '-i', intro, '-frames:v', '1', '-q:v', '2', dest + '.part.jpg'], capture_output=True)
                    if os.path.exists(dest + '.part.jpg'): os.replace(dest + '.part.jpg', dest)
            else: convert(name, dest, crop)
        convert(PORTRAIT, os.path.join(out, 'portrait.jpg'), 1)
        for gid, name in CARDS.items(): convert(name, os.path.join(out, 'card-%s.jpg' % gid), 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def store(out):
    for name, f in STORE.items():
        dest = os.path.join(out, name)
        if os.path.exists(dest): continue
        try:
            with urllib.request.urlopen(urllib.request.Request(f if f.startswith('https://') else STEAM + f, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20) as r: d = r.read()
        except Exception:
            continue
        if len(d) > 20000 and (d[:3] == b'\xff\xd8\xff' or d[:8] == b'\x89PNG\r\n\x1a\n'):
            open(dest + '.part', 'wb').write(d); os.replace(dest + '.part', dest)


def main(game, out):
    found = {}
    data = os.path.join(game, 'Data')
    for bsa in sorted(os.listdir(data)):
        if bsa.lower().endswith('.bsa') and 'texture' in bsa.lower():
            found.update(read_bsa_files(os.path.join(data, bsa), {TITLE, DESK}))
    os.makedirs(out, exist_ok=True)
    for name, png in ((TITLE, 'title.png'), (DESK, 'backdrop.png')):
        if name not in found:
            print('fnv_art: %s not in the archives' % name)
            continue
        w, h, px = decode_dds(found[name])
        write_png(os.path.join(out, png), px)
        print('fnv_art: %s %dx%d' % (png, w, h))
    pictures(game, out)


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if args[0] != '-': main(args[0], args[1])
    else: os.makedirs(args[1], exist_ok=True)
    if '--store' in sys.argv: store(args[1])
