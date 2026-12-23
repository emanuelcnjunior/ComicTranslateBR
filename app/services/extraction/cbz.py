"""Bounded CBZ reader. Never use ZipFile.extract/extractall."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import sys
import tempfile
import unicodedata
import warnings
import zipfile
import zlib
from dataclasses import dataclass, asdict
from pathlib import Path

from PIL import Image, UnidentifiedImageError

IMAGE_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)
CHUNK = 1024 * 1024


class ArchiveError(ValueError):
    """Inputs or limits do not meet the import contract."""


@dataclass(frozen=True)
class Limits:
    max_archive_bytes: int = 1024 * 1024 * 1024
    max_members: int = 5000
    max_directory_bytes: int = 16 * 1024 * 1024
    max_member_bytes: int = 64 * 1024 * 1024
    max_total_bytes: int = 2 * 1024 * 1024 * 1024
    max_ratio: int = 1000
    max_pixels: int = 40_000_000

    def __post_init__(self):
        if any(v <= 0 for v in asdict(self).values()):
            raise ArchiveError("Todos os limites devem ser positivos.")


def canonical_path(name: str) -> tuple[str, ...]:
    if not name or "\\" in name or name.startswith("/") or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ArchiveError(f"Caminho inválido: {name!r}")
    parts = name.removesuffix("/").split("/")
    for part in parts:
        n = unicodedata.normalize("NFC", part)
        if (not n or n in (".", "..") or n[-1] in " ." or any(c in '<>:"|?*' for c in n)
                or RESERVED.match(n) or len(n.encode("utf-8")) > 255):
            raise ArchiveError(f"Caminho inválido: {name!r}")
    return tuple(unicodedata.normalize("NFC", p).casefold() for p in parts)


def natural_key(name: str):
    normalized = unicodedata.normalize("NFC", name).casefold()
    return tuple((1, int(p), len(p)) if p.isascii() and p.isdigit() else (0, p)
                 for p in re.split(r"([0-9]+)", normalized))


def preflight(stream, size, limits):
    """Limit central-directory allocation before ZipFile parses it."""
    stream.seek(max(0, size - 65557))
    tail = stream.read(65557)
    # A signature in the comment is not a valid end record unless the
    # declared comment length reaches the physical end of the archive.
    pos = len(tail)
    while True:
        pos = tail.rfind(b"PK\x05\x06", 0, pos)
        if pos < 0:
            raise ArchiveError("Registro final ZIP inválido.")
        if len(tail) - pos >= 22:
            _, disk, central_disk, count_disk, count, central_size, offset, comment = struct.unpack_from("<4s4H2LH", tail, pos)
            if len(tail) - pos == 22 + comment:
                break
    if disk or central_disk or count_disk != count:
        raise ArchiveError("ZIP multidisco não suportado.")
    if count == 65535 or central_size == 0xffffffff or offset == 0xffffffff or (pos >= 20 and tail[pos-20:pos-16] == b"PK\x06\x07"):
        raise ArchiveError("ZIP64 não suportado nesta versão.")
    if count > limits.max_members or central_size > limits.max_directory_bytes:
        raise ArchiveError("Diretório central excede o limite.")
    end_offset = size - len(tail) + pos
    if offset + central_size != end_offset:
        raise ArchiveError("Estrutura ZIP não suportada ou inconsistente.")
    stream.seek(0)


def inventory(z: zipfile.ZipFile, limits: Limits):
    entries = z.infolist()
    if len(entries) > limits.max_members:
        raise ArchiveError("Quantidade de membros excede o limite.")
    total = 0
    seen = {}
    prefixes = {}
    pages, meta, ignored = [], [], []
    for i in entries:
        name = i.orig_filename
        key = canonical_path(name)
        if key in seen:
            raise ArchiveError(f"Colisão de nomes: {name!r}")
        # Even implicit directories must not collide with differently spelled paths.
        original = tuple(name.removesuffix("/").split("/"))
        for depth in range(1, len(key) + 1):
            prefix = key[:depth]
            spelling = original[:depth]
            if prefix in prefixes and prefixes[prefix] != spelling:
                raise ArchiveError(f"Colisão de diretórios: {name!r}")
            prefixes[prefix] = spelling
        seen[key] = i.is_dir()
        mode = stat.S_IFMT(i.external_attr >> 16)
        if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or (mode == stat.S_IFDIR and not i.is_dir()) or (mode == stat.S_IFREG and i.is_dir()):
            raise ArchiveError(f"Tipo de entrada proibido: {name!r}")
        if i.flag_bits & 1:
            raise ArchiveError("Arquivo criptografado não suportado.")
        if i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ArchiveError("Método de compactação não suportado.")
        if i.is_dir() and i.file_size:
            raise ArchiveError("Diretório com conteúdo não permitido.")
        if i.file_size > limits.max_member_bytes:
            raise ArchiveError("Membro excede o limite de bytes.")
        total += i.file_size
        if total > limits.max_total_bytes:
            raise ArchiveError("Total descompactado excede o limite.")
        if i.file_size > max(1, i.compress_size) * limits.max_ratio:
            raise ArchiveError("Taxa de compactação excede o limite.")
        if i.is_dir():
            continue
        ext = Path(name).suffix.lower()
        if ext in IMAGE_FORMATS:
            pages.append(i)
        elif key[-1] == "comicinfo.xml":
            meta.append(i)
        else:
            ignored.append(i)
    for key in seen:
        if any(seen.get(key[:depth]) is False for depth in range(1, len(key))):
            raise ArchiveError("Conflito entre arquivo e diretório.")
    if not pages:
        raise ArchiveError("Nenhuma imagem suportada no CBZ.")
    if len(meta) > 1:
        raise ArchiveError("Mais de um ComicInfo.xml; origem ambígua.")
    return sorted(pages, key=lambda i: natural_key(i.filename)), meta, ignored


def copy_member(z, info, dest, limits):
    digest = hashlib.sha256()
    count = 0
    with z.open(info) as src:
        # Unrecognized files are validated but never persisted.
        out = dest.open("xb") if dest is not None else None
        try:
            while chunk := src.read(CHUNK):
                count += len(chunk)
                if count > min(limits.max_member_bytes, info.file_size):
                    raise ArchiveError("Membro excede o tamanho declarado.")
                digest.update(chunk)
                if out:
                    out.write(chunk)
        finally:
            if out:
                out.close()
    if count != info.file_size:
        raise ArchiveError("Tamanho de membro inconsistente.")
    return count, digest.hexdigest()


def validate_image(path, expected, limits):
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as image:
            w, h = image.size
            if not w or not h or w * h > limits.max_pixels:
                raise ArchiveError("Dimensões da imagem excedem o limite.")
            if image.format != expected or getattr(image, "n_frames", 1) != 1:
                raise ArchiveError("Formato de imagem incompatível ou animado.")
            image.verify()
        # verify() alone does not fully decode JPEG/WebP.
        with Image.open(path) as image:
            image.load()
    return w, h


def publish_no_replace(staging: Path, output: Path):
    # Windows os.rename refuses existing targets. Linux uses atomic RENAME_NOREPLACE.
    if sys.platform == "win32":
        os.rename(staging, output)
    elif sys.platform.startswith("linux"):
        libc = ctypes.CDLL(None, use_errno=True)
        fn = getattr(libc, "renameat2", None)
        if fn is None:
            raise ArchiveError("Sistema não oferece renameat2 seguro.")
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        if fn(-100, os.fsencode(staging), -100, os.fsencode(output), 1):
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e), str(output))
    else:
        raise ArchiveError("Publicação atômica disponível em Linux e Windows.")


def process(source: Path, output: Path | None = None, limits: Limits = Limits()) -> dict:
    source = Path(source)
    output = Path(output).absolute() if output is not None else None
    if source.suffix.lower() != ".cbz":
        raise ArchiveError("V0.1.0 aceita somente arquivos CBZ.")
    if output is not None:
        if os.path.lexists(output):
            raise ArchiveError("Destino já existe; nada foi sobrescrito.")
        if not output.parent.is_dir():
            raise ArchiveError("Diretório pai do destino não existe.")
    staging = Path(tempfile.mkdtemp(prefix=".comictranslate-", dir=output.parent if output else None))
    try:
        with source.open("rb") as stream:
            initial_stat = os.fstat(stream.fileno())
            size = initial_stat.st_size
            if size > limits.max_archive_bytes:
                raise ArchiveError("Arquivo CBZ excede o limite.")
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(CHUNK), b""):
                digest.update(chunk)
            preflight(stream, size, limits)
            with zipfile.ZipFile(stream) as z:
                pages, meta, ignored = inventory(z, limits)
                (staging / "pages").mkdir()
                manifest = {"schema_version": 1, "source": {"name": source.name, "size_bytes": size, "sha256": digest.hexdigest()},
                            "pages": [], "metadata": None, "ignored": []}
                hashes = {}
                for idx, info in enumerate(pages, 1):
                    ext = Path(info.filename).suffix.lower()
                    rel = f"pages/{idx:04d}{ext}"
                    path = staging / rel
                    count, sha = copy_member(z, info, path, limits)
                    w, h = validate_image(path, IMAGE_FORMATS[ext], limits)
                    manifest["pages"].append({"index": idx, "original_path": info.filename, "path": rel,
                        "size_bytes": count, "sha256": sha, "width": w, "height": h,
                        "duplicate_of": hashes.get(sha)})
                    hashes.setdefault(sha, idx)
                if meta:
                    count, sha = copy_member(z, meta[0], staging / "ComicInfo.xml", limits)
                    manifest["metadata"] = {"original_path": meta[0].filename, "path": "ComicInfo.xml", "size_bytes": count, "sha256": sha}
                for info in ignored:
                    count, sha = copy_member(z, info, None, limits)
                    manifest["ignored"].append({"original_path": info.filename, "size_bytes": count, "sha256": sha})
            final_stat = os.fstat(stream.fileno())
            if (final_stat.st_size, final_stat.st_mtime_ns, final_stat.st_ctime_ns) != (size, initial_stat.st_mtime_ns, initial_stat.st_ctime_ns):
                raise ArchiveError("Arquivo foi alterado durante leitura.")
        manifest["page_count"] = len(pages)
        manifest["duplicate_count"] = sum(p["duplicate_of"] is not None for p in manifest["pages"])
        (staging / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if output:
            publish_no_replace(staging, output)
        return manifest
    except (OSError, zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError, zlib.error, UnicodeError, struct.error,
            Image.DecompressionBombError, Image.DecompressionBombWarning, UnidentifiedImageError, SyntaxError) as exc:
        raise ArchiveError(f"Falha ao processar CBZ: {exc}") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging)
