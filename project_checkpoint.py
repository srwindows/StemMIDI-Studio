"""Transacciones reales Guardar / No guardar para StemMIDI Studio.

No guardar recupera los archivos y el manifiesto del último punto confirmado.
Un proyecto creado pero nunca guardado se elimina íntegramente, después de
confirmación. Se guardan copias físicas verificadas, sin clonación APFS, en backup/.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

_SNAPSHOT_PREFIX = ".stemmidi_session_"


def _safe_root(root):
    root = Path(root).expanduser().absolute()
    forbidden = {Path("/"), Path.home(), Path.home() / "Desktop",
                 Path.home() / "Documents", Path.home() / "Downloads"}
    if root in forbidden or root.is_symlink() or not root.is_dir():
        raise ValueError("Carpeta de proyecto insegura o no disponible: " + str(root))
    return root.resolve()


def _inventory(root):
    result = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part.startswith((".stemmidi_copy_", ".stemmidi_revert_")) for part in rel.parts):
            continue
        if rel.parts[0].startswith(".stemmidi_savepoint"):
            continue
        if (len(rel.parts) == 2 and rel.parts[0] == "backup"
                and rel.parts[1].startswith(_SNAPSHOT_PREFIX)):
            continue
        if path.is_symlink():
            continue
        if path.is_file():
            result[rel.as_posix()] = path
    return result


def _digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _sync_dir(path):
    # No todos los sistemas permiten fsync de directorios.
    fd = os.open(path, os.O_RDONLY)
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            import errno
            if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
                raise
    finally:
        os.close(fd)


def _copy(source, destination, expected=None):
    """Copia física, atómica y verificada. Nunca clonefile ni copyfile."""
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_symlink() or destination.is_symlink():
        raise OSError("No se admiten enlaces simbólicos en las copias")
    fd, name = tempfile.mkstemp(prefix=".stemmidi_copy_", dir=destination.parent)
    temp = Path(name)
    try:
        h = hashlib.sha256()
        with os.fdopen(fd, "wb") as out, source.open("rb") as inp:
            before = os.fstat(inp.fileno())
            for block in iter(lambda: inp.read(1024 * 1024), b""):
                out.write(block)
                h.update(block)
            after = os.fstat(inp.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                raise OSError("El archivo cambió durante la copia: " + str(source))
            out.flush()
            os.fsync(out.fileno())
        digest = h.hexdigest()
        if (expected is not None and digest != expected) or _digest(temp) != digest:
            raise OSError("No se pudo verificar la copia: " + str(source))
        shutil.copystat(source, temp, follow_symlinks=False)
        os.replace(temp, destination)
        _sync_dir(destination.parent)
        return digest
    finally:
        temp.unlink(missing_ok=True)


def _index_path(prefix):
    return prefix.parent / (prefix.name + "index.json")


def _read_index(prefix):
    if prefix is None:
        return {}
    try:
        f = _index_path(prefix)
        if f.is_symlink():
            return {}
        obj = json.loads(f.read_text(encoding="utf-8"))
        return obj.get("files", {}) if obj.get("format") == 2 else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write_index(prefix, rows):
    dest = _index_path(prefix)
    fd, name = tempfile.mkstemp(prefix=prefix.name, dir=prefix.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"format": 2, "owner_pid": os.getpid(), "files": rows}, out,
                      ensure_ascii=False, sort_keys=True)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, dest)
        _sync_dir(prefix.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def _snapshot_file(prefix, rel):
    digest = hashlib.sha256(rel.encode("utf-8")).hexdigest()
    return prefix.parent / (prefix.name + digest)


def _remove_snapshot(prefix):
    if prefix is None:
        return
    # Sólo nuestras copias, nunca el backup general del usuario.
    if prefix.parent.name != "backup" or not prefix.name.startswith(_SNAPSHOT_PREFIX):
        raise ValueError("Ruta de recuperación no reconocida")
    if prefix.parent.is_symlink():
        raise OSError("Backup convertido en enlace simbólico")
    for item in prefix.parent.glob(prefix.name + "*"):
        if item.is_dir():
            raise OSError("Recuperación con ruta inesperada: " + str(item))
        item.unlink(missing_ok=True)


def _metadata(path):
    st = path.stat()
    return (st.st_mode & 0o7777, st.st_mtime_ns)


def _new_snapshot(root, previous=None):
    backup = root / "backup"
    if backup.is_symlink():
        raise OSError("La carpeta de backup no puede ser un enlace")
    backup.mkdir(exist_ok=True)
    prefix = backup / (_SNAPSHOT_PREFIX + uuid4().hex + "_")
    inventory = _inventory(root)
    prior = _read_index(previous) if previous and previous.parent == backup else {}
    rows, reusable = {}, {}
    try:
        for rel, path in inventory.items():
            digest = _digest(path)
            dest = _snapshot_file(prefix, rel)
            metadata = _metadata(path)
            candidate = reusable.get((digest, metadata))
            if candidate is None and prior.get(rel) == digest:
                candidate = _snapshot_file(previous, rel)
            # Enlaces exclusivamente entre copias de recuperación inmutables,
            # nunca al original de trabajo. Si falla, copia física normal.
            linked = False
            if candidate is not None and candidate.is_file() and not candidate.is_symlink():
                if _metadata(candidate) == metadata and _digest(candidate) == digest:
                    try:
                        os.link(candidate, dest)
                        linked = True
                    except OSError:
                        pass
            if not linked:
                if shutil.disk_usage(backup).free < path.stat().st_size + 64 * 1024 * 1024:
                    raise OSError("Espacio insuficiente para crear una recuperación segura")
                _copy(path, dest, expected=digest)
            if _digest(dest) != digest or _digest(path) != digest:
                raise OSError("El archivo cambió durante la recuperación: " + rel)
            rows[rel] = digest
            reusable[(digest, metadata)] = dest
        # Un índice durable distingue un punto terminado de uno interrumpido.
        _write_index(prefix, rows)
        return set(inventory), prefix
    except Exception:
        _remove_snapshot(prefix)
        raise


def prepare(main, *, new_project=False, created_root=False):
    root = _safe_root(main.project_dir)
    path = Path(main.project_path).absolute() if main.project_path else None
    if path is None or path.parent.resolve() != root:
        raise ValueError("El manifiesto no pertenece a la carpeta del proyecto")
    old_tx = getattr(main, "_project_transaction", None)
    if new_project:
        # Incluso antes del primer Guardar, REINICIAR necesita una
        # fotografía del proyecto recién creado. SALIR SIN GUARDAR sigue
        # eliminándolo: el checkpoint no lo convierte en guardado.
        baseline, prefix = _new_snapshot(root, old_tx.get("checkpoint") if old_tx else None)
        tx = {
            "root": root, "manifest": path, "new_project": True,
            "created_root": bool(created_root),
            "project_id": str(main.project_id),
            "baseline": baseline, "checkpoint": prefix,
        }
    else:
        from safe_file_delete import rollback_deletions
        rollback_deletions(root)
        baseline, prefix = _new_snapshot(root, old_tx.get("checkpoint") if old_tx else None)
        tx = {
            "root": root, "manifest": path, "new_project": False,
            "created_root": False, "project_id": str(main.project_id),
            "baseline": baseline, "checkpoint": prefix,
        }
    main._project_transaction = tx
    # Fully identical, abandoned durable checkpoints are redundant.
    # Never touch an active owner's group or a unique/incomplete checkpoint.
    current = _read_index(prefix)
    for idx in prefix.parent.glob(_SNAPSHOT_PREFIX + "*_index.json"):
        try:
            other = idx.with_name(idx.name[:-len("index.json")])
            if other == prefix or (old_tx and other == old_tx.get("checkpoint")) or idx.is_symlink():
                continue
            record = json.loads(idx.read_text(encoding="utf-8"))
            if record.get("format") != 2 or record.get("files") != current:
                continue
            try:
                os.kill(int(record["owner_pid"]), 0)
                continue
            except ProcessLookupError:
                pass
            if all(_snapshot_file(other, rel).is_file()
                   and not _snapshot_file(other, rel).is_symlink()
                   and _metadata(_snapshot_file(other, rel)) == _metadata(_snapshot_file(prefix, rel))
                   and _digest(_snapshot_file(other, rel)) == digest
                   for rel, digest in current.items()):
                _remove_snapshot(other)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if old_tx is not None and old_tx.get("checkpoint"):
        _remove_snapshot(old_tx["checkpoint"])
    return tx


def _verify_transaction(main, tx):
    root = _safe_root(tx["root"])
    if not main.project_dir or Path(main.project_dir).resolve() != root:
        raise ValueError("La sesión ya no corresponde al proyecto de origen")
    if str(main.project_id) != tx["project_id"]:
        raise ValueError("El identificador del proyecto ha cambiado")
    manifest = tx["manifest"]
    if manifest.is_symlink() or manifest.parent.resolve() != root:
        raise ValueError("Manifiesto del proyecto no seguro")
    return root


def _discard_unconfirmed(root, tx):
    marker = tx["manifest"]
    if not marker.is_file():
        raise OSError("Falta el manifiesto: se mantiene la carpeta por seguridad")
    data = json.loads(marker.read_text(encoding="utf-8"))
    if data.get("application") != "StemMIDI Studio" or data.get("project_id") != tx["project_id"]:
        raise ValueError("El proyecto nuevo no coincide con la sesión: no se borra")
    if tx["created_root"]:
        shutil.rmtree(root)
    else:
        # Si el usuario eligió una carpeta vacía previa, respetar ese directorio.
        for child in list(root.iterdir()):
            if child.is_symlink() or child.is_file():
                child.unlink()
            elif child.is_dir():
                shutil.rmtree(child)
    return []


def _restore_saved(root, tx):
    prefix = tx["checkpoint"]
    if prefix is None or not prefix.parent.is_dir() or prefix.parent.is_symlink():
        raise OSError("Falta el punto de recuperación; no se modifica el proyecto")
    baseline = tx["baseline"]
    saved_digests = _read_index(prefix)
    for rel in baseline:
        source = _snapshot_file(prefix, rel)
        target = root / rel
        if not source.is_file() or source.is_symlink():
            raise OSError("Falta la versión guardada de " + rel)
        if saved_digests and (rel not in saved_digests or _digest(source) != saved_digests[rel]):
            raise OSError("Copia de recuperación dañada: " + rel)
        # Rechazar un enlace insertado en cualquier carpeta del proyecto.
        if target.is_symlink() or any(
                parent.is_symlink() for parent in target.parents
                if root == parent or root in parent.parents):
            raise OSError("Ruta modificada mediante enlace: " + rel)
    from safe_file_delete import rollback_deletions
    rollback_deletions(root)
    current = _inventory(root)
    removed = []
    for rel in sorted(baseline):
        target = root / rel
        source = _snapshot_file(prefix, rel)
        if target.is_file() and not target.is_symlink() and _metadata(target) == _metadata(source) and _digest(target) == _digest(source):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".stemmidi_revert_", dir=target.parent)
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            tmp.unlink()
            _copy(source, tmp, expected=saved_digests.get(rel))
            os.replace(tmp, target)
            _sync_dir(target.parent)
        finally:
            tmp.unlink(missing_ok=True)
    for rel in sorted(set(current) - baseline, reverse=True):
        target = root / rel
        if target.is_file() and not target.is_symlink():
            target.unlink()
            removed.append(target)
    # Eliminar carpetas nuevas que queden vacías, conservando los módulos.
    for folder in sorted((p for p in root.rglob("*")
                          if p.is_dir() and not p.is_symlink()),
                         key=lambda p: len(p.parts), reverse=True):
        if folder != root / "backup":
            try:
                folder.rmdir()
            except OSError:
                pass
    return removed


def reset_new_project(main):
    """Repetir una sesión nueva sin destruir su manifiesto de arranque.

    Esta función NO equivale a salir sin guardar y no conserva contenido
    sin confirmar. El llamador debe reabrir y restituir new_project=True.
    """
    tx = getattr(main, "_project_transaction", None)
    if not tx or not tx.get("new_project") or tx.get("checkpoint") is None:
        raise ValueError("Proyecto nuevo sin punto inicial de recuperación")
    root = _verify_transaction(main, tx)
    _restore_saved(root, tx)
    from project_layout import install
    install(root)
    cleanup(main)
    return True


def discard(main):
    tx = getattr(main, "_project_transaction", None)
    if not tx:
        if getattr(main, "project_dir", None):
            raise ValueError("Sin punto de guardado verificado: no se descarta nada")
        return []
    root = _verify_transaction(main, tx)
    removed = (_discard_unconfirmed(root, tx) if tx["new_project"]
               else _restore_saved(root, tx))
    cleanup(main)
    return removed


def cleanup(main):
    tx = getattr(main, "_project_transaction", None)
    if not tx:
        return
    prefix = tx.get("checkpoint")
    if prefix is not None:
        _remove_snapshot(prefix)
    main._project_transaction = None
