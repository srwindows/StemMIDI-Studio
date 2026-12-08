"""SF2/SF3 per-track inventory and safe managed imports.

All Compositor tracks store an independent SoundFont path, None selects
the packaged GM bank. The bank is used by both CoreAudio MIDI synthesis
and offline export. User banks remain in Application Support.
"""
from __future__ import annotations
from pathlib import Path
import hashlib
import os
import shutil
import tempfile

FORMATS={".sf2",".sf3"}
MAX_BANK_BYTES=2*1024**3
def managed_dir():
    import sys
    if sys.platform=="darwin":
        return Path.home()/"Library"/"Application Support"/"StemMIDI Studio"/"SoundFonts"
    return Path.home()/".local"/"share"/"StemMIDI Studio"/"SoundFonts"

def _validate_bank(path):
    file=Path(path).expanduser()
    if not file.is_file() or file.suffix.lower() not in FORMATS:
        raise ValueError("Elige un banco SoundFont SF2/SF3 válido")
    size=file.stat().st_size
    if size<100 or size>MAX_BANK_BYTES:
        raise ValueError("Tamaño de SoundFont fuera de rango")
    with file.open("rb") as fh:
        header=fh.read(12)
    if len(header)!=12 or header[:4]!=b"RIFF" or header[8:12]!=b"sfbk":
        raise ValueError("El banco no es un SoundFont RIFF SF2/SF3")
    return file.resolve()

def builtin_bank():
    from soundfont_catalog import system_soundfont
    path=system_soundfont()
    return _validate_bank(path) if path else None

def banks():
    """Choices (title, path) including bundled and locally installed banks."""
    result=[]
    default=builtin_bank()
    if default:
        result.append(("FluidR3 GM · integrado",str(default)))
    folder=managed_dir()
    if folder.is_dir():
        for child in sorted(folder.iterdir(),key=lambda p:p.name.casefold()):
            if child.suffix.lower() not in FORMATS or not child.is_file():continue
            try:
                valid=_validate_bank(child)
                if default is None or valid!=default:
                    result.append((child.stem+" · "+child.suffix[1:].upper(),str(valid)))
            except (ValueError,OSError):
                continue
    return result

def import_bank(path):
    """Copy an externally selected bank only after checking available space."""
    original=_validate_bank(path)
    directory=managed_dir()
    directory.mkdir(parents=True,exist_ok=True)
    if directory.resolve() in original.parents:
        return str(original)
    free=shutil.disk_usage(directory).free
    size=original.stat().st_size
    if free<size+96*1024**2:
        raise OSError("No hay espacio suficiente para instalar el SoundFont")
    target=directory/original.name
    if target.is_file():
        if target.stat().st_size==size:
            with original.open("rb") as lhs,target.open("rb") as rhs:
                def digest(stream):
                    h=hashlib.sha256()
                    for block in iter(lambda:stream.read(1024*1024),b""):
                        h.update(block)
                    return h.digest()
                if digest(lhs)==digest(rhs):
                    return str(target.resolve())
        target=directory/(original.stem+"_"+hashlib.sha256(
            str(original).encode("utf8")).hexdigest()[:10]+original.suffix.lower())
    temporary=None
    try:
        with tempfile.NamedTemporaryFile("wb",dir=directory,
                  prefix=".sf_import_",suffix=".tmp",delete=False) as out:
            temporary=Path(out.name)
            with original.open("rb") as inp:
                shutil.copyfileobj(inp,out,1024**2)
            out.flush()
            os.fsync(out.fileno())
        _validate_header_after_copy(temporary)
        os.replace(temporary,target)
        return str(target.resolve())
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)

def _validate_header_after_copy(path):
    with Path(path).open("rb") as f:header=f.read(12)
    if header[:4]!=b"RIFF" or header[8:12]!=b"sfbk":
        raise ValueError("SoundFont inválido durante la copia")

def bank_for_track(track):
    selected=track.get("soundfont")
    if selected is None or selected=="":
        return builtin_bank()
    return _validate_bank(selected)
