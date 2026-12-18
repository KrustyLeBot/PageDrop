"""The hosted sites: one folder each, under sites/public or sites/private.

An upload is either one .html file (saved as index.html) or a .zip of a whole site (index.html plus its css, js,
images...). It is unpacked into /data/tmp first and only renamed into place once complete, so a visitor never sees
half a site, and replacing a site swaps it in one rename.
"""
from __future__ import annotations

import re
import shutil
import stat
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .config import Config

VISIBILITIES = ("public", "private")
NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
MAX_FILES = 5000


class SiteError(Exception):
    pass


@dataclass
class Site:
    name: str
    visibility: str
    files: int
    size: int
    updated: float

    @property
    def url(self) -> str:
        return f"/{self.visibility}/{self.name}/"


def check_name(name: str) -> str:
    name = (name or "").strip().lower()
    if not NAME.match(name):
        raise SiteError("Nom invalide : lettres minuscules, chiffres et tirets (ex. taiwan-voyage), 64 caractères max.")
    return name


def check_visibility(visibility: str) -> str:
    if visibility not in VISIBILITIES:
        raise SiteError("Visibilité invalide.")
    return visibility


def slugify(text: str) -> str:
    """A suggested name from a file name: 'Taïwan Voyage.html' -> 'taiwan-voyage'."""
    import unicodedata
    text = unicodedata.normalize("NFKD", PurePosixPath(text).stem).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:64].strip("-")


class Sites:
    def __init__(self, config: Config):
        self.config = config

    def folder(self, visibility: str, name: str) -> Path:
        return self.config.sites / check_visibility(visibility) / check_name(name)

    def find(self, name: str) -> str | None:
        """The visibility a site of this name has, if any (a name is unique across public and private)."""
        for visibility in VISIBILITIES:
            if (self.config.sites / visibility / name).is_dir():
                return visibility
        return None

    def list(self) -> list[Site]:
        found = []
        for visibility in VISIBILITIES:
            root = self.config.sites / visibility
            for folder in root.iterdir() if root.is_dir() else ():
                if not folder.is_dir() or not NAME.match(folder.name):
                    continue
                files = [p for p in folder.rglob("*") if p.is_file()]
                found.append(Site(folder.name, visibility, len(files), sum(p.stat().st_size for p in files),
                                  max([folder.stat().st_mtime] + [p.stat().st_mtime for p in files])))
        return sorted(found, key=lambda s: s.name)

    def install(self, name: str, visibility: str, filename: str, source: Path, replace: bool) -> Site:
        """Put the uploaded file (already on disk at source) in place as the site name."""
        name, visibility = check_name(name), check_visibility(visibility)
        existing = self.find(name)
        if existing and not replace:
            raise SiteError(f"« {name} » existe déjà ({existing}) : coche « Remplacer » pour l'écraser.")
        lower = filename.lower()
        staging = self.config.tmp / f"site-{uuid.uuid4().hex}"
        staging.mkdir()
        try:
            if lower.endswith((".html", ".htm")):
                shutil.copyfile(source, staging / "index.html")
            elif lower.endswith(".zip"):
                self._unzip(source, staging)
            else:
                raise SiteError("Envoie un fichier .html, ou un .zip contenant un index.html.")
            if not (staging / "index.html").is_file():
                raise SiteError("Le .zip ne contient pas d'index.html (à la racine, ou dans un seul dossier).")
            target = self.config.sites / visibility / name
            old = None
            if existing:
                old = self.config.tmp / f"old-{uuid.uuid4().hex}"
                (self.config.sites / existing / name).rename(old)
            staging.rename(target)
            staging = old  # the replaced site, removed below
        finally:
            if staging is not None and staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
        return next(s for s in self.list() if s.name == name)

    def _unzip(self, source: Path, into: Path) -> None:
        limit = self.config.max_upload_mb * 1024 * 1024 * 4  # unpacked size, against zip bombs
        try:
            archive = zipfile.ZipFile(source)
        except zipfile.BadZipFile:
            raise SiteError("Ce fichier n'est pas un .zip valide.") from None
        with archive:
            entries = [i for i in archive.infolist() if not i.is_dir() and not _junk(i.filename)]
            if not entries:
                raise SiteError("Le .zip est vide.")
            if len(entries) > MAX_FILES:
                raise SiteError(f"Le .zip contient plus de {MAX_FILES} fichiers.")
            if sum(i.file_size for i in entries) > limit:
                raise SiteError("Le .zip décompressé est trop gros.")
            paths = [_safe_path(i.filename) for i in entries]
            # a zip made by "compress this folder" has everything under one folder: that folder is the site
            prefix = None
            if all(len(p.parts) > 1 for p in paths) and len({p.parts[0] for p in paths}) == 1:
                prefix = paths[0].parts[0]
            for info, path in zip(entries, paths):
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise SiteError(f"Lien symbolique refusé dans le .zip : {info.filename}")
                if prefix:
                    path = PurePosixPath(*path.parts[1:])
                target = into.joinpath(*path.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    # zipfile checks each file's size and CRC as it reads it: a lying header fails here
                    with archive.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                except (zipfile.BadZipFile, EOFError, OSError, NotImplementedError) as error:
                    raise SiteError(f"Le .zip est illisible ({info.filename} : {error}).") from None
            if not (into / "index.html").is_file():
                # a single .html at the root under another name is the page
                pages = [p for p in into.iterdir() if p.is_file() and p.suffix.lower() in (".html", ".htm")]
                if len(pages) == 1:
                    pages[0].rename(into / "index.html")

    def delete(self, name: str) -> None:
        name = check_name(name)
        visibility = self.find(name)
        if not visibility:
            raise SiteError(f"« {name} » n'existe pas.")
        trash = self.config.tmp / f"deleted-{uuid.uuid4().hex}"
        (self.config.sites / visibility / name).rename(trash)  # gone for visitors at once
        shutil.rmtree(trash, ignore_errors=True)

    def move(self, name: str, visibility: str) -> None:
        name, visibility = check_name(name), check_visibility(visibility)
        current = self.find(name)
        if not current:
            raise SiteError(f"« {name} » n'existe pas.")
        if current != visibility:
            (self.config.sites / current / name).rename(self.config.sites / visibility / name)

    def rename(self, name: str, new_name: str) -> None:
        name, new_name = check_name(name), check_name(new_name)
        current = self.find(name)
        if not current:
            raise SiteError(f"« {name} » n'existe pas.")
        if new_name != name:
            if self.find(new_name):
                raise SiteError(f"« {new_name} » existe déjà.")
            (self.config.sites / current / name).rename(self.config.sites / current / new_name)

    def resolve(self, visibility: str, name: str, path: str) -> Path | None:
        """The file to serve for /<visibility>/<name>/<path>, or None. Never anything outside the site folder."""
        if visibility not in VISIBILITIES or not NAME.match(name):
            return None
        root = (self.config.sites / visibility / name).resolve()
        if not root.is_dir():
            return None
        try:
            parts = _safe_path(path).parts if path else ()
        except SiteError:
            return None
        if any(p.startswith(".") for p in parts):
            return None
        target = root.joinpath(*parts).resolve()
        if target != root and root not in target.parents:
            return None
        if target.is_dir():
            target = target / "index.html"
        return target if target.is_file() else None

    def cleanup_tmp(self, older_than: float = 3600) -> None:
        """Leftovers of uploads interrupted by a restart."""
        now = time.time()
        for item in self.config.tmp.iterdir():
            try:
                if now - item.stat().st_mtime > older_than:
                    shutil.rmtree(item) if item.is_dir() else item.unlink()
            except OSError:
                pass


def _junk(name: str) -> bool:
    parts = PurePosixPath(name.replace("\\", "/")).parts
    return any(p == "__MACOSX" or p in (".DS_Store", "Thumbs.db", "desktop.ini") for p in parts)


def _safe_path(name: str) -> PurePosixPath:
    name = name.replace("\\", "/")
    path = PurePosixPath(name)
    if (name.startswith("/") or not path.parts or any(p in ("..", "") for p in path.parts)
            or ":" in path.parts[0] or "\0" in name):
        raise SiteError(f"Chemin refusé : {name}")
    return path
