"""
Dock Flotante
=============
Un lanzador de aplicaciones flotante, siempre visible, que se expande según
la cantidad de aplicaciones agregadas.

- Clic en el orbe: expandir / contraer el menú.
- Arrastrar el orbe: mover el dock a cualquier parte de la pantalla.
- Arrastrar archivos (.exe, .lnk, carpetas, documentos…) sobre el dock: agregarlos.
- Botón "+": agregar aplicaciones eligiendo el ejecutable.
- Clic derecho sobre un icono: abrir, ver ubicación, renombrar, cambiar icono,
  mover, quitar.
- Clic derecho sobre el orbe: opciones (columnas, iniciar con el sistema, salir).

Requiere: Python 3.9+ y PySide6  (pip install PySide6)
"""

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from PySide6.QtCore import (
    QAbstractAnimation, QBuffer, QDir, QEasingCurve, QFileInfo, QParallelAnimationGroup,
    QPropertyAnimation, QSequentialAnimationGroup, QIODevice, QMargins, QPoint, QPointF, QRect,
    QRectF, QSize, QStandardPaths, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QGuiApplication, QIcon, QImage,
    QCursor, QLinearGradient, QPainter, QPalette, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QColorDialog, QDialog, QFileDialog,
    QFileIconProvider, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QComboBox, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

# --------------------------------------------------------------------------
# Constantes de diseño
# --------------------------------------------------------------------------
APP_NAME = "Dock Flotante"
APP_ID = "DockFlotante"

ORB = 56          # diámetro del orbe
BTN = 52          # tamaño de cada botón de aplicación
ICON = 36         # tamaño del icono dentro del botón
SP = 8            # separación entre botones
PAD = 10          # margen interior del panel
GAP = 8           # separación entre orbe y panel
ANIM_MS = 200     # duración de la animación

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

ACCENT_A = QColor("#7C5CFF")
ACCENT_B = QColor("#3AA0FF")

STYLE = """
/* Fondo transparente: alfa 2 de 255 (invisible) para que los espacios entre
   iconos sigan recibiendo clics y archivos arrastrados en Windows. */
#panel {
    background: rgba(0, 0, 0, 2);
    border: none;
    border-radius: 18px;
}
#panel[drop="true"] {
    border: 2px dashed rgba(110, 168, 254, 210);
    background: rgba(110, 168, 254, 28);
}
QToolButton#app {
    border: none;
    border-radius: 12px;
    background: transparent;
}
QToolButton#app:hover   { background: rgba(255, 255, 255, 30); }
QToolButton#app:pressed { background: rgba(255, 255, 255, 55); }
QToolButton#app[open="true"] {
    background: transparent;
}
QToolButton#add {
    border: 2px dashed rgba(255, 255, 255, 70);
    border-radius: 12px;
    color: rgba(255, 255, 255, 170);
    font-size: 24px;
    font-weight: 300;
    background: transparent;
}
QToolButton#add:hover {
    border-color: #6EA8FE;
    color: #6EA8FE;
    background: rgba(110, 168, 254, 25);
}
QToolTip {
    background: #1d2029; color: #f0f0f0;
    border: 1px solid #3a3f4d; padding: 4px 8px; border-radius: 6px;
}
QMenu {
    background: #1d2029; color: #e8e8e8;
    border: 1px solid #3a3f4d; border-radius: 8px; padding: 6px;
}
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 5px; }
QMenu::item:selected { background: #3a4a6b; }
QMenu::item:disabled { color: #777; }
QMenu::separator { height: 1px; background: #3a3f4d; margin: 5px 8px; }
"""


# --------------------------------------------------------------------------
# Configuración persistente
# --------------------------------------------------------------------------
def config_file() -> Path:
    base = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
    base.mkdir(parents=True, exist_ok=True)
    return base / "config.json"


def load_config() -> dict:
    default = {"apps": [], "pos": None, "max_cols": 6, "collapse_on_launch": True}
    try:
        with open(config_file(), encoding="utf-8") as f:
            data = json.load(f)
        default.update(data)
    except (OSError, ValueError):
        pass
    return default


def save_config(cfg: dict) -> None:
    try:
        tmp = config_file().with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, config_file())
    except OSError as exc:
        print("No se pudo guardar la configuración:", exc, file=sys.stderr)


def log_error(context: str, exc: BaseException) -> None:
    """Guarda errores en errores.log (con pythonw no hay consola donde verlos)."""
    try:
        with open(config_file().parent / "errores.log", "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {context}: {exc!r}\n")
            f.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    except OSError:
        pass
    print(context, exc, file=sys.stderr)


# --------------------------------------------------------------------------
# Utilidades de sistema
# --------------------------------------------------------------------------
_icon_provider = None
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
IMAGE_EXTS = (".ico", ".png", ".svg", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")


def system_icon(path: str) -> QIcon:
    global _icon_provider
    if _icon_provider is None:
        _icon_provider = QFileIconProvider()
    return _icon_provider.icon(QFileInfo(path))


def icons_dir() -> Path:
    d = config_file().parent / "icons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_name(path: str, prefix: str = "") -> Path:
    h = hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()[:16]
    return icons_dir() / f"{prefix}{h}.ico"


def _opaque_width(img: QImage) -> int:
    """Ancho de la zona no transparente (para detectar iconos pequeños
    centrados en un lienzo grande, típico del tamaño 'jumbo' de Windows)."""
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    data = bytes(img.constBits())[: bpl * h]
    lo, hi = w, -1
    for y in range(h):
        alphas = data[y * bpl + 3: y * bpl + w * 4: 4]
        for x, a in enumerate(alphas):
            if a > 16:
                lo = min(lo, x)
                break
        for x in range(len(alphas) - 1, -1, -1):
            if alphas[x] > 16:
                hi = max(hi, x)
                break
    return max(0, hi - lo + 1)


def icon_to_images(icon: QIcon) -> list:
    """Obtiene el icono en varios tamaños, sin agrandar imágenes pequeñas."""
    images = []
    if icon.isNull():
        return images
    for s in ICO_SIZES:
        img = icon.pixmap(QSize(s, s)).toImage()
        if img.isNull():
            continue
        img = img.convertToFormat(QImage.Format_ARGB32)
        img.setDevicePixelRatio(1.0)
        native = max(img.width(), img.height())
        if native < s and s > 48:
            continue  # no hay versión real de este tamaño
        if native != s:
            img = img.scaled(s, s, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if img.width() != s or img.height() != s:  # centrar si no es cuadrado
                canvas = QImage(s, s, QImage.Format_ARGB32)
                canvas.fill(Qt.transparent)
                p = QPainter(canvas)
                p.drawImage((s - img.width()) // 2, (s - img.height()) // 2, img)
                p.end()
                img = canvas
        if s >= 128 and _opaque_width(img) < s * 0.45:
            continue  # icono pequeño dentro de un lienzo grande: se ve mal
        images.append(img)
    return images


def images_to_ico(images: list) -> bytes:
    """Construye un archivo .ico multi-tamaño (entradas PNG, Windows Vista+)."""
    blobs = []
    for img in images:
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        blobs.append((img.width(), img.height(), bytes(buf.data())))
        buf.close()
    out = [struct.pack("<HHH", 0, 1, len(blobs))]
    offset = 6 + 16 * len(blobs)
    for w, h, data in blobs:
        out.append(struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    out.extend(d for _, _, d in blobs)
    return b"".join(out)


# ---- Accesos directos de Internet (.url) y Steam ---------------------------
STEAM_URL_RE = re.compile(r"steam://(?:rungameid|run|launch|nav/games/details)/(\d+)", re.I)


def read_url_file(path: str) -> dict:
    """Lee un acceso directo .url (formato INI [InternetShortcut])."""
    import configparser
    for enc in ("utf-8-sig", "mbcs" if IS_WIN else "latin-1", "latin-1"):
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            cp.read(path, encoding=enc)
            break
        except (UnicodeDecodeError, configparser.Error, LookupError):
            continue
    else:
        return {}
    if not cp.has_section("InternetShortcut"):
        return {}
    sec = cp["InternetShortcut"]
    return {"url": sec.get("url", ""), "icon_file": sec.get("iconfile", ""),
            "icon_index": sec.get("iconindex", "0")}


def steam_root():
    """Carpeta de instalación de Steam (o None)."""
    candidates = []
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                candidates.append(winreg.QueryValueEx(k, "SteamPath")[0])
        except OSError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                candidates.append(os.path.join(os.environ[env], "Steam"))
    elif IS_MAC:
        candidates.append(str(Path.home() / "Library/Application Support/Steam"))
    else:
        candidates += [str(Path.home() / ".steam/steam"), str(Path.home() / ".local/share/Steam")]
    for c in candidates:
        if c and os.path.isdir(c):
            return Path(os.path.normpath(c))
    return None


def steam_libraries(root: Path) -> list:
    libs = [root]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            p = Path(m.group(1).replace("\\\\", "\\"))
            if p not in libs:
                libs.append(p)
    except OSError:
        pass
    return libs


def steam_game_name(appid: str):
    root = steam_root()
    if not root:
        return None
    for lib in steam_libraries(root):
        acf = lib / "steamapps" / f"appmanifest_{appid}.acf"
        try:
            m = re.search(r'"name"\s+"([^"]+)"', acf.read_text(encoding="utf-8", errors="replace"))
            if m:
                return m.group(1)
        except OSError:
            continue
    return None


def steam_icon_file(appid: str):
    """Busca el icono del juego en la caché de Steam."""
    root = steam_root()
    if not root:
        return None
    cache = root / "appcache" / "librarycache"
    old = cache / f"{appid}_icon.jpg"            # formato antiguo
    if old.is_file():
        return str(old)
    folder = cache / appid                        # formato nuevo: carpeta por juego
    if folder.is_dir():
        from PySide6.QtGui import QImageReader
        best = None
        for f in folder.rglob("*"):
            if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".ico"):
                continue
            size = QImageReader(str(f)).size()
            if size.isValid() and size.width() == size.height() and size.width() >= 16:
                if best is None or size.width() > best[0]:
                    best = (size.width(), str(f))
        if best:
            return best[1]
    return None


def url_shortcut_icon_source(path: str):
    """Devuelve el archivo del que sacar el icono de un acceso .url."""
    info = read_url_file(path)
    icon_file = os.path.expandvars(info.get("icon_file", "") or "")
    if icon_file and os.path.isfile(icon_file):
        return icon_file
    m = STEAM_URL_RE.search(info.get("url", ""))
    if m:
        return steam_icon_file(m.group(1))
    return None


def shortcuts_dir() -> Path:
    d = config_file().parent / "accesos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_steam_shortcut(url: str):
    """Crea un .url para un enlace steam:// soltado directamente desde Steam."""
    m = STEAM_URL_RE.search(url)
    if not m:
        return None
    appid = m.group(1)
    name = steam_game_name(appid) or f"Steam {appid}"
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .") or f"Steam {appid}"
    dest = shortcuts_dir() / f"{safe}.url"
    icon = steam_icon_file(appid) or ""
    dest.write_text(
        f"[InternetShortcut]\nURL=steam://rungameid/{appid}\nIconIndex=0\nIconFile={icon}\n",
        encoding="utf-8")
    return str(dest)


# ---- Importar juegos instalados de Steam ----------------------------------
STEAM_NON_GAMES = {"228980"}       # Steamworks Common Redistributables
STEAM_NON_GAME_RE = re.compile(
    r"(redistributable|proton|steam linux runtime|steamvr|steamworks|dedicated server|sdk$)", re.I)
SKIP_EXE_RE = re.compile(
    r"(unins|crash|report|redist|setup|install|vcredist|vc_redist|dxsetup|directx|dotnet|"
    r"prereq|easyanticheat|eac_|battleye|be_service|helper|cefprocess|webhelper|update|patcher|"
    r"launcherpatch|ue4prereq|uploader|benchmark|config|settings|touchup|cleanup)", re.I)
SKIP_DIR_RE = re.compile(r"^(_commonredist|redist|redistributables?|directx|dotnet|vcredist|"
                         r"support|__installer|installers?|prereqs?|easyanticheat|battleye)$", re.I)


def steamapps_dirs_from(folder: str) -> list:
    """Acepta la carpeta de Steam, la de steamapps o la de steamapps\\common."""
    p = Path(folder)
    if p.name.lower() == "common" and p.parent.name.lower() == "steamapps":
        return [p.parent]
    if p.name.lower() == "steamapps":
        return [p]
    if (p / "steamapps").is_dir():
        return [p / "steamapps"]
    if p.is_dir():                     # una carpeta cualquiera con juegos dentro
        return [p]
    return []


def find_steamapps_dirs() -> list:
    dirs = []
    root = steam_root()
    if root:
        dirs += [lib / "steamapps" for lib in steam_libraries(root)]
    if IS_WIN:
        dirs.append(Path(r"C:\Program Files (x86)\Steam\steamapps"))
    seen, out = set(), []
    for d in dirs:
        key = os.path.normcase(str(d))
        if key not in seen and d.is_dir():
            seen.add(key)
            out.append(d)
    return out


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def find_game_exe(folder: Path):
    """Elige el ejecutable principal de un juego (el que da el mejor icono)."""
    if not folder.is_dir():
        return None
    target = _norm(folder.name)
    best, best_score, seen = None, None, 0
    for dirpath, dirnames, filenames in os.walk(folder):
        depth = len(Path(dirpath).relative_to(folder).parts)
        dirnames[:] = [d for d in dirnames if not SKIP_DIR_RE.match(d)] if depth < 3 else []
        for f in filenames:
            if not f.lower().endswith(".exe") or SKIP_EXE_RE.search(f):
                continue
            seen += 1
            full = Path(dirpath) / f
            try:
                size = full.stat().st_size
            except OSError:
                continue
            stem = _norm(full.stem)
            score = 0
            if stem and target and (stem in target or target in stem):
                score += 1000
            score -= depth * 120
            score += min(size // (1024 * 1024), 300)          # MB, con tope
            if best_score is None or score > best_score:
                best, best_score = full, score
        if seen > 400:
            break
    return str(best) if best else None


def _acf_value(text: str, key: str):
    m = re.search(r'"%s"\s+"([^"]*)"' % key, text, re.I)
    return m.group(1) if m else None


def steam_installed_games(steamapps_dirs: list) -> list:
    """Lista de juegos: {appid, name, folder, exe, icon}. Usa appmanifest_*.acf;
    las carpetas de common sin manifiesto se agregan por su ejecutable."""
    games, used_folders = [], set()
    for sa in steamapps_dirs:
        sa = Path(sa)
        common = sa / "common" if (sa / "common").is_dir() else sa
        for acf in sorted(sa.glob("appmanifest_*.acf")):
            try:
                text = acf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            appid, name = _acf_value(text, "appid"), _acf_value(text, "name")
            installdir = _acf_value(text, "installdir")
            if not appid or not name or appid in STEAM_NON_GAMES or STEAM_NON_GAME_RE.search(name):
                continue
            folder = common / installdir if installdir else None
            if folder is not None:
                used_folders.add(os.path.normcase(str(folder)))
            exe = find_game_exe(folder) if folder is not None else None
            games.append({"appid": appid, "name": name, "folder": str(folder) if folder else "",
                          "exe": exe, "icon": exe or steam_icon_file(appid)})
        # Carpetas sin manifiesto (copias manuales, otra carpeta elegida, etc.)
        if common.is_dir():
            for sub in sorted(common.iterdir()):
                if not sub.is_dir() or os.path.normcase(str(sub)) in used_folders:
                    continue
                if STEAM_NON_GAME_RE.search(sub.name) or SKIP_DIR_RE.match(sub.name):
                    continue
                exe = find_game_exe(sub)
                if exe:
                    games.append({"appid": None, "name": sub.name, "folder": str(sub),
                                  "exe": exe, "icon": exe})
    games.sort(key=lambda g: g["name"].lower())
    return games


def create_steam_game_shortcut(appid: str, name: str, icon_file: str = "") -> str:
    """Crea un acceso .url (steam://rungameid/...) con el icono indicado."""
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .") or f"Steam {appid}"
    dest = shortcuts_dir() / f"{safe}.url"
    dest.write_text(
        f"[InternetShortcut]\nURL=steam://rungameid/{appid}\nIconIndex=0\n"
        f"IconFile={icon_file or ''}\n", encoding="utf-8")
    return str(dest)


def save_icon_as_ico(source_path: str, dest: Path, _depth: int = 0) -> bool:
    """Guarda el icono de `source_path` como .ico en `dest`."""
    try:
        if source_path.lower().endswith(".url") and _depth == 0:
            src = url_shortcut_icon_source(source_path)
            if src and save_icon_as_ico(src, dest, _depth + 1):
                return True
        if source_path.lower().endswith(".ico") and os.path.isfile(source_path):
            shutil.copyfile(source_path, dest)
            return True
        if source_path.lower().endswith(IMAGE_EXTS) and os.path.isfile(source_path):
            icon = QIcon(source_path)
        else:
            icon = system_icon(source_path)
        images = icon_to_images(icon)
        if not images:
            return False
        dest.write_bytes(images_to_ico(images))
        return True
    except OSError as exc:
        print("No se pudo guardar el icono:", exc, file=sys.stderr)
        return False


def ensure_icon_cache(entry: dict) -> bool:
    """Crea el .ico original del archivo si aún no existe. Devuelve True si cambió."""
    cached = entry.get("ico")
    if cached and os.path.exists(cached):
        return False
    if not os.path.exists(entry["path"]):
        return False
    dest = _cache_name(entry["path"])
    if save_icon_as_ico(entry["path"], dest):
        entry["ico"] = str(dest)
        return True
    return False


def icon_for(entry: dict) -> QIcon:
    for key in ("icon", "ico"):          # personalizado > original guardado
        p = entry.get(key)
        if p and os.path.exists(p):
            ic = QIcon(p)
            if not ic.isNull():
                return ic
    return system_icon(entry["path"])


def delete_icon_files(entry: dict) -> None:
    """Borra los .ico guardados (y el .url que creó el dock, si lo hay)."""
    for key in ("icon", "ico", "path"):
        p = entry.get(key)
        if not p:
            continue
        parent = Path(p).parent
        if parent == icons_dir() or (key == "path" and parent == shortcuts_dir()):
            try:
                os.remove(p)
            except OSError:
                pass


def display_name(path: str) -> str:
    p = Path(path)
    if p.suffix.lower() in (".exe", ".lnk", ".app", ".url", ".bat", ".cmd", ".desktop"):
        return p.stem
    return p.name or str(p)


def launch_path(path: str) -> None:
    """Abre una aplicación, acceso directo, carpeta o documento."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    folder = os.path.dirname(path) or None

    if IS_WIN:
        if path.lower().endswith(".exe"):
            try:
                DETACHED = 0x00000008
                NEW_GROUP = 0x00000200
                subprocess.Popen([path], cwd=folder, creationflags=DETACHED | NEW_GROUP,
                                 close_fds=True)
                return
            except OSError:
                pass  # p. ej. requiere permisos de administrador -> usar el shell
        os.startfile(path)  # type: ignore[attr-defined]
    elif path.lower().endswith(".url"):
        url = read_url_file(path).get("url")
        if not url:
            raise OSError("El acceso directo .url no contiene una dirección.")
        subprocess.Popen(["open" if IS_MAC else "xdg-open", url], start_new_session=True)
    elif IS_MAC:
        subprocess.Popen(["open", path])
    else:
        if path.endswith(".desktop"):
            subprocess.Popen(["gio", "launch", path], start_new_session=True)
        elif os.path.isfile(path) and os.access(path, os.X_OK):
            subprocess.Popen([path], cwd=folder, start_new_session=True)
        else:
            subprocess.Popen(["xdg-open", path], start_new_session=True)


def reveal_path(path: str) -> None:
    """Muestra el archivo en el explorador del sistema."""
    if IS_WIN:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    elif IS_MAC:
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) or "."])


# ---- Shell de Windows: Propiedades / Ejecutar como administrador ----------
def _shell_execute_ex(path: str, verb: str, hwnd: int = 0) -> None:
    """Llama a ShellExecuteExW. verb='properties' abre el diálogo de
    Propiedades de Windows; verb='runas' ejecuta como administrador."""
    import ctypes
    from ctypes import wintypes as wt

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wt.HWND),
            ("lpVerb", wt.LPCWSTR), ("lpFile", wt.LPCWSTR),
            ("lpParameters", wt.LPCWSTR), ("lpDirectory", wt.LPCWSTR),
            ("nShow", ctypes.c_int), ("hInstApp", wt.HINSTANCE),
            ("lpIDList", ctypes.c_void_p), ("lpClass", wt.LPCWSTR),
            ("hkeyClass", wt.HKEY), ("dwHotKey", wt.DWORD),
            ("hIconOrMonitor", wt.HANDLE), ("hProcess", wt.HANDLE),
        ]

    SEE_MASK_INVOKEIDLIST = 0x0000000C
    SW_SHOW = 5
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_INVOKEIDLIST if verb == "properties" else 0
    info.hwnd = hwnd or None
    info.lpVerb = verb
    info.lpFile = os.path.normpath(path)
    info.lpDirectory = os.path.dirname(os.path.normpath(path)) or None
    info.nShow = SW_SHOW

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wt.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.get_last_error()
        if err == 1223:      # el usuario canceló el aviso de UAC
            return
        raise ctypes.WinError(err)


def show_properties(path: str, hwnd: int = 0) -> None:
    _shell_execute_ex(path, "properties", hwnd)


def run_as_admin(path: str, hwnd: int = 0) -> None:
    _shell_execute_ex(path, "runas", hwnd)


def shortcut_target(lnk_path: str):
    """Devuelve la ruta de destino de un acceso directo .lnk (o None)."""
    if not IS_WIN or not lnk_path.lower().endswith(".lnk"):
        return None
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
           "(New-Object -ComObject WScript.Shell).CreateShortcut($env:DOCK_LNK).TargetPath")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            env={**os.environ, "DOCK_LNK": lnk_path}, capture_output=True,
            timeout=8, creationflags=0x08000000)  # CREATE_NO_WINDOW
        target = out.stdout.decode("utf-8", "replace").strip()
        return target or None
    except (OSError, subprocess.SubprocessError):
        return None


# ---- Detección de aplicaciones en pantalla completa (Windows) -------------
class FullscreenWatcher:
    """Indica si la ventana activa ocupa todo el monitor donde está el dock
    (juegos en pantalla completa o ventana sin bordes, videos, F11…)."""

    _SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                      "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
                      "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"}
    TOLERANCE = 3          # píxeles de margen (algunas apps dejan 1-2 px)
    WS_CAPTION = 0x00C00000
    GWL_STYLE = -16
    GA_ROOT = 2
    GA_ROOTOWNER = 3
    MONITOR_DEFAULTTONEAREST = 2
    DWMWA_EXTENDED_FRAME_BOUNDS = 9

    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.ct, self.wt = ctypes, wt

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                        ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]
        self.MONITORINFO = MONITORINFO

        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetForegroundWindow.restype = wt.HWND
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        u.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
        u.MonitorFromWindow.restype = wt.HMONITOR
        u.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
        u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        u.IsZoomed.argtypes = [wt.HWND]
        u.IsWindowVisible.argtypes = [wt.HWND]
        u.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        self.user32 = u

        try:
            self.shell32 = ctypes.WinDLL("shell32")
            self.shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
        except (OSError, AttributeError):
            self.shell32 = None
        try:
            self.dwm = ctypes.WinDLL("dwmapi")
            self.dwm.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        except OSError:
            self.dwm = None

    # -- utilidades --
    def foreground_root(self):
        u = self.user32
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return None
        return u.GetAncestor(hwnd, self.GA_ROOT) or hwnd

    def monitor_of(self, hwnd):
        return self.user32.MonitorFromWindow(hwnd, self.MONITOR_DEFAULTTONEAREST) if hwnd else None

    def _class(self, hwnd) -> str:
        buf = self.ct.create_unicode_buffer(256)
        self.user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    def _rects(self, hwnd):
        """Rectángulo normal y, si existe, el rectángulo visible según DWM."""
        ct, wt = self.ct, self.wt
        out = []
        r = wt.RECT()
        if self.user32.GetWindowRect(hwnd, ct.byref(r)):
            out.append((r.left, r.top, r.right, r.bottom))
        if self.dwm is not None:
            r2 = wt.RECT()
            if self.dwm.DwmGetWindowAttribute(hwnd, self.DWMWA_EXTENDED_FRAME_BOUNDS,
                                              ct.byref(r2), ct.sizeof(r2)) == 0:
                out.append((r2.left, r2.top, r2.right, r2.bottom))
        return out

    def _covers(self, rect, mon) -> bool:
        t = self.TOLERANCE
        return (rect[0] <= mon[0] + t and rect[1] <= mon[1] + t
                and rect[2] >= mon[2] - t and rect[3] >= mon[3] - t)

    # -- análisis principal --
    def inspect(self, dock_hwnd: int) -> dict:
        """Devuelve un diccionario con los datos de la ventana activa y la
        decisión en 'result': True (pantalla completa), False, o None
        (la ventana activa es del propio dock: no cambiar nada)."""
        ct, wt, u = self.ct, self.wt, self.user32
        info = {"result": False}
        root = self.foreground_root()
        if not root:
            info["motivo"] = "sin ventana activa"
            return info
        info["hwnd"] = hex(root)
        pid = wt.DWORD()
        u.GetWindowThreadProcessId(root, ct.byref(pid))
        if pid.value == os.getpid():
            info.update(result=None, motivo="ventana del dock")
            return info
        cls = self._class(root)
        info["clase"] = cls
        if cls in self._SHELL_CLASSES:
            info["motivo"] = "escritorio/barra de tareas"
            return info

        mon_handle = self.monitor_of(root)
        if dock_hwnd and mon_handle != self.monitor_of(dock_hwnd):
            info["motivo"] = "otro monitor"
            return info
        mi = self.MONITORINFO()
        mi.cbSize = ct.sizeof(mi)
        if not u.GetMonitorInfoW(mon_handle, ct.byref(mi)):
            info["motivo"] = "sin info de monitor"
            return info
        m = mi.rcMonitor
        mon = (m.left, m.top, m.right, m.bottom)
        info["monitor"] = mon

        # 1) Pantalla completa exclusiva (Direct3D)
        if self.shell32 is not None:
            state = ct.c_int(0)
            if self.shell32.SHQueryUserNotificationState(ct.byref(state)) == 0:
                info["quns"] = state.value
                if state.value == 3:
                    info.update(result=True, motivo="Direct3D exclusivo")
                    return info

        # 2) Ventana (o ventana sin bordes) que cubre todo el monitor
        rects = self._rects(root)
        info["rects"] = rects
        if not any(self._covers(r, mon) for r in rects):
            info["motivo"] = "no cubre el monitor"
            return info
        style = u.GetWindowLongW(root, self.GWL_STYLE) & 0xFFFFFFFF
        has_caption = (style & self.WS_CAPTION) == self.WS_CAPTION
        zoomed = bool(u.IsZoomed(root))
        info.update(estilo=hex(style), barra_titulo=has_caption, maximizada=zoomed)
        if zoomed and has_caption:
            # ventana maximizada normal con la barra de tareas oculta automáticamente
            info["motivo"] = "maximizada con barra de título"
            return info
        info.update(result=True, motivo="cubre el monitor")
        return info

    def check(self, dock_hwnd: int):
        return self.inspect(dock_hwnd)["result"]


class AppBarNotifier:
    """Registra el dock como 'appbar' (sin reservar espacio) para recibir el
    aviso ABN_FULLSCREENAPP que Windows envía al abrir/cerrar una app en
    pantalla completa: el mismo aviso que usa la barra de tareas."""

    ABM_NEW, ABM_REMOVE = 0, 1
    ABN_FULLSCREENAPP = 2

    def __init__(self, hwnd: int):
        import ctypes
        from ctypes import wintypes as wt
        self.ct = ctypes

        class APPBARDATA(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND),
                        ("uCallbackMessage", wt.UINT), ("uEdge", wt.UINT),
                        ("rc", wt.RECT), ("lParam", wt.LPARAM)]
        self.APPBARDATA = APPBARDATA
        self.shell32 = ctypes.WinDLL("shell32")
        self.shell32.SHAppBarMessage.argtypes = [wt.DWORD, ctypes.POINTER(APPBARDATA)]
        self.shell32.SHAppBarMessage.restype = ctypes.c_size_t
        user32 = ctypes.WinDLL("user32")
        user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
        user32.RegisterWindowMessageW.restype = wt.UINT
        self.message_id = user32.RegisterWindowMessageW("DockFlotanteAppBarMsg")
        self.hwnd = hwnd
        self.registered = bool(self._call(self.ABM_NEW))

    def _call(self, msg):
        abd = self.APPBARDATA()
        abd.cbSize = self.ct.sizeof(abd)
        abd.hWnd = self.hwnd
        abd.uCallbackMessage = self.message_id
        return self.shell32.SHAppBarMessage(msg, self.ct.byref(abd))

    def remove(self):
        if self.registered:
            self._call(self.ABM_REMOVE)
            self.registered = False


# ---- Inicio automático (Windows) -----------------------------------------
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _autostart_command() -> str:
    if getattr(sys, "frozen", False):          # ejecutable creado con PyInstaller
        return f'"{sys.executable}"'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    return f'"{exe}" "{os.path.abspath(__file__)}"'


def autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_ID)
            return True
    except OSError:
        return False


def set_autostart(enable: bool) -> None:
    if not IS_WIN:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enable:
            winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, _autostart_command())
        else:
            try:
                winreg.DeleteValue(key, APP_ID)
            except FileNotFoundError:
                pass


# --------------------------------------------------------------------------
# Widgets
# --------------------------------------------------------------------------
class Orb(QWidget):
    """Botón circular: clic = expandir/contraer, arrastrar = mover el dock."""

    clicked = Signal()
    dragFinished = Signal()
    menuRequested = Signal(QPoint)

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(ORB, ORB)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{APP_NAME}\nClic: abrir/cerrar · Arrastrar: mover\nClic derecho: opciones")
        self.expanded = False
        self.highlight = False
        self.count = 0
        self._hover = False
        self._press = None
        self._win_start = QPoint()
        self._moving = False

    # -- ratón --
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._win_start = self.window().pos()
            self._moving = False

    def mouseMoveEvent(self, e):
        if self._press is None:
            return
        delta = e.globalPosition().toPoint() - self._press
        if not self._moving and delta.manhattanLength() > 5:
            self._moving = True
            self.setCursor(Qt.ClosedHandCursor)
        if self._moving:
            self.window().move(self._win_start + delta)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._press is None:
            return
        moved = self._moving
        self._press = None
        self._moving = False
        self.setCursor(Qt.PointingHandCursor)
        if moved:
            self.dragFinished.emit()
        else:
            self.clicked.emit()

    def contextMenuEvent(self, e):
        self.menuRequested.emit(e.globalPos())

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    # -- dibujo --
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)

        # Fondo invisible (alfa 1): no se ve, pero hace que toda el área del
        # orbe responda al ratón. En Windows los píxeles 100 % transparentes
        # dejan pasar los clics a la ventana de atrás.
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 1))
        p.drawEllipse(r)

        if self.highlight:
            color = QColor("#4ADE80")          # verde al arrastrar archivos encima
        elif self._hover:
            color = QColor(255, 255, 255)
        else:
            color = QColor(255, 255, 255, 225)

        c = r.center()
        if self.expanded:
            # "×"
            pen = QPen(color, 2.5, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            d = 4.5          # mitad del tamaño anterior (antes 9)
            p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
            p.drawLine(QPointF(c.x() + d, c.y() - d), QPointF(c.x() - d, c.y() + d))
        else:
            # cuadrícula 2x2 (más grande al pasar el ratón)
            s, gap = (12.0, 5.0) if self._hover else (11.0, 5.0)
            draw_grid_glyph(p, c, color, s, gap)


def is_category(item: dict) -> bool:
    return item.get("type") == "category"


CAT = 46        # tamaño de los orbes de categoría
CAT_SP = 6      # separación vertical entre categorías
CAT_PALETTE = [
    ("Rojo", "#FF6B6B"), ("Naranjo", "#F4A261"), ("Amarillo", "#FFD166"),
    ("Verde", "#06D6A0"), ("Celeste", "#4CC9F0"), ("Azul", "#5B8CFF"),
    ("Morado", "#B388FF"), ("Rosado", "#FF8FAB"), ("Blanco", "#FFFFFF"),
]


def next_category_color(used) -> str:
    used = {str(u).lower() for u in used}
    for _, hexcode in CAT_PALETTE:
        if hexcode.lower() not in used:
            return hexcode
    return CAT_PALETTE[len(used) % len(CAT_PALETTE)][1]


def color_swatch(hexcode: str, size: int = 16) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(0, 0, 0, 90), 1))
    p.setBrush(QColor(hexcode))
    p.drawRoundedRect(QRectF(1.5, 1.5, size - 3, size - 3), 4, 4)
    p.end()
    return QIcon(pm)


def draw_grid_glyph(p: QPainter, c: QPointF, color: QColor, s: float, gap: float,
                    radius: float = 3.0) -> None:
    """Dibuja el icono del dock: cuatro cuadrados redondeados en 2x2."""
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    for dx in (-1, 1):
        for dy in (-1, 1):
            x = c.x() + (gap / 2 if dx > 0 else -gap / 2 - s)
            y = c.y() + (gap / 2 if dy > 0 else -gap / 2 - s)
            p.drawRoundedRect(QRectF(x, y, s, s), radius, radius)


def make_add_button(parent, tooltip: str) -> QToolButton:
    add = QToolButton(parent)
    add.setObjectName("add")
    add.setText("+")
    f = add.font()
    f.setPixelSize(26)
    add.setFont(f)
    add.setFixedSize(BTN, BTN)
    add.setCursor(Qt.PointingHandCursor)
    add.setToolTip(tooltip)
    return add


def clear_grid(grid: QGridLayout) -> None:
    while grid.count():
        item = grid.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()


# --------------------------------------------------------------------------
# Ventanas emergentes con los colores del sistema y siempre encima
# --------------------------------------------------------------------------
def system_theme():
    """(oscuro, color_de_énfasis) según la configuración del sistema."""
    dark = None
    try:
        cs = QGuiApplication.styleHints().colorScheme()      # Qt 6.5+
        if cs == Qt.ColorScheme.Dark:
            dark = True
        elif cs == Qt.ColorScheme.Light:
            dark = False
    except AttributeError:
        pass
    accent = None
    if IS_WIN:
        try:
            import winreg
            if dark is None:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                    dark = winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
        except OSError:
            pass
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
                abgr = winreg.QueryValueEx(k, "AccentColor")[0] & 0xFFFFFFFF
                accent = QColor(abgr & 0xFF, (abgr >> 8) & 0xFF, (abgr >> 16) & 0xFF)
        except OSError:
            pass
    pal = QGuiApplication.palette()
    if dark is None:
        dark = pal.color(QPalette.Window).lightness() < 128
    if accent is None or not accent.isValid():
        try:
            accent = pal.color(QPalette.Accent)               # Qt 6.6+
        except AttributeError:
            accent = pal.color(QPalette.Highlight)
    return dark, accent


def themed_stylesheet() -> str:
    dark, accent = system_theme()
    if dark:
        bg, fg, field, border, btn, btn_hover, muted = (
            "#202020", "#F3F3F3", "#2D2D2D", "#454545", "#2D2D2D", "#383838", "#A0A0A0")
    else:
        bg, fg, field, border, btn, btn_hover, muted = (
            "#F3F3F3", "#1B1B1B", "#FFFFFF", "#C8C8C8", "#FFFFFF", "#EAEAEA", "#5F5F5F")
    acc = accent.name()
    acc_fg = "#000000" if accent.lightness() > 150 else "#FFFFFF"
    acc_hover = accent.lighter(115).name() if dark else accent.darker(110).name()
    return f"""
    QDialog, QMessageBox, QInputDialog, QColorDialog {{
        background: {bg}; color: {fg}; font-size: 13px;
    }}
    QLabel {{ color: {fg}; background: transparent; }}
    QLabel#hint {{ color: {muted}; }}
    QLineEdit, QSpinBox {{
        background: {field}; color: {fg}; border: 1px solid {border};
        border-bottom: 2px solid {acc}; border-radius: 5px; padding: 6px 8px;
        selection-background-color: {acc}; selection-color: {acc_fg};
    }}
    QPushButton {{
        background: {btn}; color: {fg}; border: 1px solid {border};
        border-radius: 5px; padding: 6px 16px; min-width: 70px;
    }}
    QPushButton:hover {{ background: {btn_hover}; }}
    QPushButton:default, QPushButton#primary {{
        background: {acc}; color: {acc_fg}; border: 1px solid {acc};
    }}
    QPushButton:default:hover, QPushButton#primary:hover {{ background: {acc_hover}; }}
    QListWidget {{
        background: {field}; color: {fg}; border: 1px solid {border};
        border-radius: 6px; padding: 4px; outline: none;
    }}
    QListWidget::item {{ padding: 5px 4px; border-radius: 4px; }}
    QListWidget::item:hover {{ background: {btn_hover}; }}
    QListWidget::item:selected {{ background: {btn_hover}; color: {fg}; }}
    QComboBox {{
        background: {field}; color: {fg}; border: 1px solid {border};
        border-radius: 5px; padding: 6px 8px;
    }}
    QComboBox QAbstractItemView {{
        background: {field}; color: {fg}; selection-background-color: {acc};
        selection-color: {acc_fg}; border: 1px solid {border};
    }}
    QToolButton#swatch {{
        border: 2px solid transparent; border-radius: 15px;
        min-width: 26px; min-height: 26px; max-width: 26px; max-height: 26px;
    }}
    QToolButton#swatch:checked {{ border: 2px solid {fg}; }}
    QToolButton#swatch:hover {{ border: 2px solid {muted}; }}
    """


def _dark_title_bar(widget, dark: bool) -> None:
    """Barra de título oscura en Windows 10/11 cuando el sistema está en modo oscuro."""
    if not IS_WIN:
        return
    try:
        import ctypes
        value = ctypes.c_int(1 if dark else 0)
        hwnd = int(widget.winId())
        for attr in (20, 19):          # DWMWA_USE_IMMERSIVE_DARK_MODE (nuevo / antiguo)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except (OSError, AttributeError, ValueError):
        pass


def prepare_dialog(dlg) -> None:
    """Colores del sistema + siempre encima de las demás aplicaciones."""
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    dlg.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    dlg.setStyleSheet(themed_stylesheet())
    dark, _ = system_theme()
    _dark_title_bar(dlg, dark)


def run_dialog(dlg) -> int:
    prepare_dialog(dlg)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg.exec()


def ask_text(parent, title: str, label: str, text: str = ""):
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setTextValue(text)
    dlg.setOkButtonText("Aceptar")
    dlg.setCancelButtonText("Cancelar")
    ok = run_dialog(dlg) == QDialog.Accepted
    return dlg.textValue(), ok


def ask_item(parent, title: str, label: str, items: list):
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setComboBoxItems(items)
    dlg.setComboBoxEditable(False)
    dlg.setOkButtonText("Aceptar")
    dlg.setCancelButtonText("Cancelar")
    ok = run_dialog(dlg) == QDialog.Accepted
    return dlg.textValue(), ok


def _message(parent, icon, text: str, buttons, default=None):
    box = QMessageBox(icon, APP_NAME, text, buttons, parent)
    if default is not None:
        box.setDefaultButton(default)
    for b in box.buttons():
        role = box.standardButton(b)
        b.setText({QMessageBox.Yes: "Sí", QMessageBox.No: "No",
                   QMessageBox.Ok: "Aceptar", QMessageBox.Cancel: "Cancelar"}.get(role, b.text()))
    return run_dialog(box)


def ask_question(parent, text: str) -> bool:
    return _message(parent, QMessageBox.Question, text,
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes


def show_warning(parent, text: str) -> None:
    _message(parent, QMessageBox.Warning, text, QMessageBox.Ok)


def show_info(parent, text: str) -> None:
    _message(parent, QMessageBox.Information, text, QMessageBox.Ok)


def ask_color(parent, initial: QColor, title: str):
    dlg = QColorDialog(initial, parent)
    dlg.setWindowTitle(title)
    if run_dialog(dlg) == QDialog.Accepted and dlg.selectedColor().isValid():
        return dlg.selectedColor()
    return None


class CategoryDialog(QDialog):
    """Crear o editar una categoría: nombre y color."""

    def __init__(self, parent, title: str, name: str, color: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(360)
        self.color = QColor(color)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Nombre de la categoría"))
        self.name_edit = QLineEdit(name)
        self.name_edit.selectAll()
        lay.addWidget(self.name_edit)

        lay.addSpacing(4)
        lay.addWidget(QLabel("Color"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for label, hexcode in CAT_PALETTE:
            b = QToolButton()
            b.setObjectName("swatch")
            b.setCheckable(True)
            b.setToolTip(label)
            b.setIcon(color_swatch(hexcode, 22))
            b.setIconSize(QSize(20, 20))
            b.setCursor(Qt.PointingHandCursor)
            b.setProperty("hex", hexcode)
            b.setChecked(hexcode.lower() == self.color.name().lower())
            b.clicked.connect(lambda _=False, h=hexcode: self._set_color(QColor(h)))
            self.group.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        custom_row = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(26, 26)
        custom = QPushButton("Personalizado…")
        custom.clicked.connect(self._pick_custom)
        custom_row.addWidget(self.preview)
        custom_row.addWidget(custom)
        custom_row.addStretch(1)
        lay.addLayout(custom_row)

        hint = QLabel("Este color se usa en el icono de la categoría.")
        hint.setObjectName("hint")
        lay.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Aceptar")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        lay.addSpacing(6)
        lay.addLayout(buttons)
        self._update_preview()

    def _set_color(self, c: QColor):
        self.color = c
        for b in self.group.buttons():
            b.setChecked(str(b.property("hex")).lower() == c.name().lower())
        self._update_preview()

    def _update_preview(self):
        self.preview.setPixmap(color_swatch(self.color.name(), 26).pixmap(26, 26))

    def _pick_custom(self):
        c = ask_color(self, self.color, "Color personalizado")
        if c is not None:
            self._set_color(c)

    def _accept(self):
        if self.name_edit.text().strip():
            self.accept()
        else:
            self.name_edit.setFocus()

    def values(self):
        return self.name_edit.text().strip(), self.color.name()


class SteamImportDialog(QDialog):
    """Lista de juegos de Steam con casillas y categoría de destino."""

    NEW = "__nueva__"

    def __init__(self, parent, games: list, categories: list):
        super().__init__(parent)
        self.setWindowTitle("Importar juegos de Steam")
        self.setMinimumSize(440, 520)
        self.games = games
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(QLabel(f"Encontré {len(games)} juego(s) instalados que aún no están en el dock."))

        self.list = QListWidget()
        self.list.setIconSize(QSize(28, 28))
        for g in games:
            it = QListWidgetItem(g["name"])
            icon_src = g.get("icon")
            if icon_src and os.path.exists(icon_src):
                ic = system_icon(icon_src) if icon_src.lower().endswith(".exe") else QIcon(icon_src)
                it.setIcon(ic)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setToolTip(g.get("folder") or "")
            self.list.addItem(it)
        lay.addWidget(self.list, 1)

        sel_row = QHBoxLayout()
        all_btn = QPushButton("Marcar todos")
        none_btn = QPushButton("Desmarcar todos")
        all_btn.clicked.connect(lambda: self._check_all(True))
        none_btn.clicked.connect(lambda: self._check_all(False))
        sel_row.addWidget(all_btn)
        sel_row.addWidget(none_btn)
        sel_row.addStretch(1)
        lay.addLayout(sel_row)

        lay.addWidget(QLabel("Guardar en la categoría"))
        self.combo = QComboBox()
        steam_idx = -1
        for i, c in enumerate(categories):
            self.combo.addItem(color_swatch(c.get("color") or "#FFFFFF"), c["name"], c["id"])
            if c["name"].lower() == "steam":
                steam_idx = i
        if steam_idx < 0:
            self.combo.addItem("➕  Nueva categoría «Steam»", self.NEW)
            self.combo.setCurrentIndex(self.combo.count() - 1)
        else:
            self.combo.setCurrentIndex(steam_idx)
        lay.addWidget(self.combo)

        hint = QLabel("Los juegos se abren a través de Steam (logros, nube y overlay funcionan).")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Importar")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)
        lay.addLayout(buttons)
        self.list.itemChanged.connect(lambda _: self._update_ok())
        self._update_ok()

    def _check_all(self, value: bool):
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Checked if value else Qt.Unchecked)

    def _update_ok(self):
        n = len(self.selected())
        self.ok.setText(f"Importar ({n})")
        self.ok.setEnabled(n > 0)

    def selected(self) -> list:
        return [g for i, g in enumerate(self.games)
                if self.list.item(i).checkState() == Qt.Checked]

    def target_id(self):
        return self.combo.currentData()


class CategoryAddOrb(QWidget):
    """Botón '+' al final de la columna de categorías."""

    def __init__(self, dock: "Dock", parent):
        super().__init__(parent)
        self.dock = dock
        self.setFixedSize(CAT, CAT)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Nueva categoría…")
        self._hover = False

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            QTimer.singleShot(0, self.dock.new_category)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 2))
        p.drawEllipse(QRectF(self.rect()).adjusted(2, 2, -2, -2))
        c = QColor(255, 255, 255, 230 if self._hover else 140)
        pen = QPen(c, 1.6, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(QColor(255, 255, 255, 25) if self._hover else Qt.NoBrush)
        p.drawEllipse(r)
        p.setPen(QPen(c, 2, Qt.SolidLine, Qt.RoundCap))
        m = r.center()
        d = 5
        p.drawLine(QPointF(m.x() - d, m.y()), QPointF(m.x() + d, m.y()))
        p.drawLine(QPointF(m.x(), m.y() - d), QPointF(m.x(), m.y() + d))


class AppButton(QToolButton):
    def __init__(self, entry: dict, dock: "Dock", parent):
        super().__init__(parent)
        self.entry = entry
        self.setObjectName("app")
        self.setFixedSize(BTN, BTN)
        self.setIconSize(QSize(ICON, ICON))
        self.setIcon(icon_for(entry))
        self.setCursor(Qt.PointingHandCursor)
        missing = "" if os.path.exists(entry["path"]) else "\n⚠ No se encuentra el archivo"
        self.setToolTip(f"{entry['name']}{missing}")
        if missing:
            # Sin fondo de color: solo el icono atenuado
            pm = icon_for(entry).pixmap(QSize(ICON, ICON))
            if pm.isNull():
                pm = system_icon(QDir.rootPath()).pixmap(QSize(ICON, ICON))
        if missing and not pm.isNull():
            faded = QPixmap(pm.size())
            faded.setDevicePixelRatio(pm.devicePixelRatio())
            faded.fill(Qt.transparent)
            painter = QPainter(faded)
            painter.setOpacity(0.4)
            painter.drawPixmap(0, 0, pm)
            painter.end()
            self.setIcon(QIcon(faded))
        self.clicked.connect(lambda: dock.launch(self.entry))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pt: dock.app_menu(self.entry, self.mapToGlobal(pt)))


class CategoryOrb(QWidget):
    """Categoría bajo el orbe principal: el mismo icono de cuatro cuadrados,
    pintado con el color de la categoría."""

    def __init__(self, cat: dict, dock: "Dock", parent):
        super().__init__(parent)
        self.cat = cat
        self.dock = dock
        self.setFixedSize(CAT, CAT)
        self.setCursor(Qt.PointingHandCursor)
        self.is_open = False
        self.highlight = False
        self._hover = False
        n = len(cat.get("apps", []))
        self.setToolTip(f"{cat['name']}\n{n} aplicación{'es' if n != 1 else ''} · clic para abrir\n"
                        "Clic derecho: color, nombre y más")

    def color(self) -> QColor:
        c = QColor(self.cat.get("color") or "#FFFFFF")
        return c if c.isValid() else QColor("#FFFFFF")

    def set_open(self, value: bool):
        self.is_open = value
        self.update()

    def set_highlight(self, value: bool):
        if self.highlight != value:
            self.highlight = value
            self.update()

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.dock.toggle_category(self.cat)

    def contextMenuEvent(self, e):
        self.dock.category_menu(self.cat, e.globalPos())

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        base = self.color()

        # Fondo casi invisible para recibir clics (ver Orb.paintEvent)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 2))
        p.drawEllipse(r)

        if self.is_open or self.highlight:
            ring = QColor(base)
            ring.setAlpha(150)
            p.setPen(QPen(ring, 1.5))
            p.setBrush(Qt.NoBrush)           # sin fondo de color
            p.drawEllipse(r.adjusted(1, 1, -1, -1))

        color = QColor(base)
        if not (self._hover or self.is_open):
            color.setAlpha(215)
        s = 10.0 if (self._hover or self.is_open) else 9.0
        draw_grid_glyph(p, r.center(), color, s, 4.0, 2.5)


# --------------------------------------------------------------------------
# Animación de aparición de iconos
# --------------------------------------------------------------------------
DIRECTIONS = {"auto": "Automática", "down": "Abajo", "up": "Arriba",
              "right": "Derecha", "left": "Izquierda"}
ITEM_MS = 300        # duración de la animación de cada icono
STAGGER_MS = 26      # retraso entre un icono y el siguiente


def animate_items(owner, widgets, starts, finals, appear=True, on_done=None,
                  duration=ITEM_MS, stagger=STAGGER_MS):
    """Desliza cada widget de `starts` a `finals` con fundido, uno tras otro.
    Al aparecer, al terminar se quita el efecto de opacidad para que los
    iconos queden nítidos y sin costo extra de dibujo."""
    group = QParallelAnimationGroup(owner)
    order = range(len(widgets)) if appear else range(len(widgets) - 1, -1, -1)
    for n, i in enumerate(order):
        w, s, f = widgets[i], starts[i], finals[i]
        eff = QGraphicsOpacityEffect(w)
        eff.setOpacity(0.0 if appear else 1.0)
        w.setGraphicsEffect(eff)
        w.move(s)
        w.show()
        seq = QSequentialAnimationGroup()
        if n * stagger:
            seq.addPause(n * stagger)
        par = QParallelAnimationGroup()
        mv = QPropertyAnimation(w, b"pos")
        mv.setDuration(duration)
        mv.setStartValue(s)
        mv.setEndValue(f)
        mv.setEasingCurve(QEasingCurve.OutCubic if appear else QEasingCurve.InCubic)
        op = QPropertyAnimation(eff, b"opacity")
        op.setDuration(int(duration * (0.75 if appear else 0.9)))
        op.setStartValue(0.0 if appear else 1.0)
        op.setEndValue(1.0 if appear else 0.0)
        op.setEasingCurve(QEasingCurve.OutQuad if appear else QEasingCurve.InQuad)
        par.addAnimation(mv)
        par.addAnimation(op)
        seq.addAnimation(par)
        group.addAnimation(seq)

    def done():
        if appear:
            for w in widgets:
                try:
                    w.setGraphicsEffect(None)
                except RuntimeError:      # el widget ya fue eliminado
                    pass
        if on_done is not None:
            on_done()

    group.finished.connect(done)
    group.start(QAbstractAnimation.DeleteWhenStopped)
    return group


def offset_toward(direction: str, dist: int) -> QPoint:
    """Desplazamiento inicial: los iconos llegan desde el lado del que se abren."""
    return {"right": QPoint(-dist, 0), "left": QPoint(dist, 0),
            "down": QPoint(0, -dist), "up": QPoint(0, dist)}.get(direction, QPoint())


class SubPanel(QWidget):
    """Sub-dock de una categoría: ventana flotante propia que se abre al
    costado (o arriba/abajo) del icono de la categoría, en la dirección
    elegida, y crece según la cantidad de apps."""

    def __init__(self, dock: "Dock"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setAcceptDrops(True)
        self.dock = dock
        self.cat = None
        self.direction = "right"
        self.buttons = []
        self._group = None
        self.panel = QFrame(self)
        self.panel.setObjectName("panel")

    def _cols(self) -> int:
        n = len(self.cat["apps"]) + 1 if self.cat else 1
        return max(1, min(n, int(self.dock.cfg.get("max_cols", 6))))

    def _size(self) -> QSize:
        n = len(self.cat["apps"]) + 1 if self.cat else 1
        cols = self._cols()
        rows = math.ceil(n / cols)
        return QSize(2 * PAD + cols * BTN + (cols - 1) * SP,
                     2 * PAD + rows * BTN + (rows - 1) * SP)

    def _cell(self, i: int) -> QPoint:
        cols = self._cols()
        r, c = divmod(i, cols)
        if self.direction == "left":            # que el primer icono quede junto a la categoría
            c = cols - 1 - c
        if self.direction == "up":
            rows = math.ceil((len(self.cat["apps"]) + 1) / cols)
            r = rows - 1 - r
        return QPoint(PAD + c * (BTN + SP), PAD + r * (BTN + SP))

    def show_for(self, cat: dict):
        self.cat = cat
        self.rebuild(animate=False)
        self.reposition()
        self.show()
        self.raise_()
        self._animate_in()

    def _animate_in(self):
        if self._group is not None:
            try:
                self._group.stop()
            except RuntimeError:
                pass
        finals = [self._cell(i) for i in range(len(self.buttons))]
        off = offset_toward(self.direction, 26)
        starts = [f + off for f in finals]
        self._group = animate_items(self, self.buttons, starts, finals, appear=True,
                                    duration=ITEM_MS - 40, stagger=STAGGER_MS - 6)

    def rebuild(self, animate: bool = False):
        for b in self.buttons:
            b.setParent(None)
            b.deleteLater()
        self.buttons = []
        if not self.cat:
            return
        for entry in self.cat["apps"]:
            self.buttons.append(AppButton(entry, self.dock, self.panel))
        add = make_add_button(self.panel, f"Agregar aplicación a «{self.cat['name']}»…\n"
                                          "(también puedes arrastrarla aquí)")
        add.clicked.connect(lambda: self.dock.add_dialog(self.cat["apps"]))
        self.buttons.append(add)
        self.panel.setFixedSize(self._size())
        for i, b in enumerate(self.buttons):
            b.move(self._cell(i))
            b.show()
        if animate:
            self._animate_in()

    def reposition(self):
        b = self.dock.orb_rect_for(self.cat)      # posición final (aunque esté animándose)
        if b is None:
            return
        size = self._size()
        screen = QGuiApplication.screenAt(b.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        d = self.dock.sub_direction(b, size, avail)
        if d != self.direction:
            self.direction = d
            for i, btn in enumerate(self.buttons):
                btn.move(self._cell(i))
        first = PAD + BTN // 2          # centro del primer icono respecto al borde
        if d == "right":
            x, y = b.right() + 1 + GAP, b.center().y() - first
        elif d == "left":
            x, y = b.left() - GAP - size.width(), b.center().y() - first
        elif d == "down":
            x, y = b.center().x() - first, b.bottom() + 1 + GAP
        else:  # up
            x, y = b.center().x() - first, b.top() - GAP - size.height()
        if d == "left":
            x = b.left() - GAP - size.width()
        x = max(avail.left(), min(x, avail.right() - size.width()))
        y = max(avail.top(), min(y, avail.bottom() - size.height()))
        self.setGeometry(QRect(QPoint(x, y), size))
        self.panel.setGeometry(QRect(QPoint(0, 0), size))


# --------------------------------------------------------------------------
# Ventana principal
# --------------------------------------------------------------------------
class Dock(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setAcceptDrops(True)

        self.cfg = load_config()
        # Elementos del menú principal: apps y categorías (con sus propias apps)
        self.apps: list = []
        for item in self.cfg.get("apps", []):
            if is_category(item):
                item.setdefault("id", uuid.uuid4().hex[:12])
                item.pop("icon", None)
                item["apps"] = [a for a in item.get("apps", []) if a.get("path")]
                if not item.get("color"):
                    item["color"] = next_category_color(
                        c.get("color") for c in self.apps if is_category(c))
                self.apps.append(item)
            elif item.get("path"):
                self.apps.append(item)
        # Ya no hay apps sueltas: las que no tengan categoría pasan a "General"
        loose = [i for i in self.apps if not is_category(i)]
        if loose:
            general = next((c for c in self.apps if is_category(c) and c["name"] == "General"), None)
            if general is None:
                general = {"type": "category", "id": uuid.uuid4().hex[:12], "name": "General",
                           "color": next_category_color(
                               c.get("color") for c in self.apps if is_category(c)),
                           "apps": []}
                self.apps.insert(0, general)
            general["apps"].extend(loose)
            self.apps = [i for i in self.apps if is_category(i)]
            self.cfg["apps"] = self.apps
            save_config(self.cfg)
        self.sub = SubPanel(self)
        # Versión 2: volver a leer los iconos de accesos .url (Steam), que antes
        # se guardaban con el icono genérico del navegador.
        if int(self.cfg.get("icon_version", 1)) < 2:
            for a in self.iter_apps():
                if a["path"].lower().endswith(".url") and a.get("ico"):
                    try:
                        os.remove(a["ico"])
                    except OSError:
                        pass
                    a["ico"] = None
            self.cfg["icon_version"] = 2
        # Guardar como .ico el icono original de apps agregadas en versiones previas
        if any([ensure_icon_cache(a) for a in self.iter_apps()]) or self.cfg.get("icon_version") == 2:
            self.cfg["apps"] = self.apps
            save_config(self.cfg)
        self.expanded = False
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._hidden_fullscreen = False
        self._expand_left = False
        self._expand_up = False

        self.orb = Orb(self)
        self.orb.clicked.connect(self.toggle)
        self.orb.dragFinished.connect(self._after_drag)
        self.orb.menuRequested.connect(self.orb_menu)

        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        self.grid = QGridLayout(self.panel)
        self.grid.setContentsMargins(PAD, PAD, PAD, PAD)
        self.grid.setSpacing(SP)
        self.panel.hide()

        # Columna de categorías bajo el orbe
        self.column = QWidget(self)
        self.column.hide()
        self._column_up = False

        self._col_group = None
        self._col_dir = "down"

        self.orb_global = self._initial_orb_pos()
        self.rebuild_panel()
        self._apply_geometry(self._target_rect(False))

        # Ocultar sobre aplicaciones en pantalla completa
        self._fs_watcher = None
        self._appbar = None
        self._appbar_fs_hwnd = None      # ventana que Windows reportó en pantalla completa
        self._diag_until = 0.0
        self._diag_file = config_file().parent / "diagnostico_pantalla_completa.txt"
        if IS_WIN:
            try:
                self._fs_watcher = FullscreenWatcher()
            except Exception as exc:  # noqa: BLE001
                log_error("No se pudo iniciar la detección de pantalla completa", exc)
            try:
                self._appbar = AppBarNotifier(self._hwnd())
                QApplication.instance().aboutToQuit.connect(self._appbar.remove)
            except Exception as exc:  # noqa: BLE001
                log_error("No se pudo registrar el aviso de pantalla completa", exc)
                self._appbar = None
        if self._fs_watcher is not None:
            self._fs_timer = QTimer(self)
            self._fs_timer.setInterval(500)
            self._fs_timer.timeout.connect(self._check_fullscreen)
            self._fs_timer.start()

    # ---------------- pantalla completa ----------------
    def nativeEvent(self, event_type, message):
        """Recibe el aviso ABN_FULLSCREENAPP de Windows."""
        if self._appbar is not None and bytes(event_type) == b"windows_generic_MSG":
            try:
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(int(message))
                if (msg.message == self._appbar.message_id
                        and msg.wParam == AppBarNotifier.ABN_FULLSCREENAPP):
                    if msg.lParam:
                        self._appbar_fs_hwnd = self._fs_watcher.foreground_root() if self._fs_watcher else None
                    else:
                        self._appbar_fs_hwnd = None
                    self._diag(f"AVISO DE WINDOWS: pantalla completa {'ABIERTA' if msg.lParam else 'CERRADA'}")
                    QTimer.singleShot(0, self._check_fullscreen)
            except Exception as exc:  # noqa: BLE001
                log_error("Error leyendo el aviso de pantalla completa", exc)
        return super().nativeEvent(event_type, message)

    def _diag(self, text: str):
        if time.time() < self._diag_until:
            try:
                with open(self._diag_file, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%H:%M:%S')}  {text}\n")
            except OSError:
                pass

    def start_diagnostic(self):
        try:
            self._diag_file.write_text(
                "Diagnóstico de pantalla completa (30 segundos)\n"
                "Abre tu juego o app en pantalla completa durante este tiempo.\n\n",
                encoding="utf-8")
        except OSError as exc:
            show_warning(self, f"No se pudo crear el archivo:\n{exc}")
            return
        self._diag_until = time.time() + 30
        show_info(
                self,
            "Se registrará durante 30 segundos lo que ve el dock.\n\n"
            "Cierra este aviso y abre ahora tu juego o app en pantalla completa.\n"
            "Al terminar se abrirá el archivo con el resultado.")
        self._diag_until = time.time() + 30
        QTimer.singleShot(31000, self._finish_diagnostic)

    def _finish_diagnostic(self):
        self._diag_until = 0.0
        try:
            if IS_WIN:
                os.startfile(str(self._diag_file))  # type: ignore[attr-defined]
            else:
                reveal_path(str(self._diag_file))
        except OSError:
            pass

    def _check_fullscreen(self):
        enabled = bool(self.cfg.get("hide_on_fullscreen", True))
        if not enabled:
            if self._hidden_fullscreen:
                self._hidden_fullscreen = False
                self.show()
            return
        # No interferir mientras el usuario interactúa con el dock
        if (self.orb._press is not None or QApplication.activePopupWidget()
                or QApplication.activeModalWidget()):
            return
        try:
            dock_hwnd = self._hwnd()
            info = self._fs_watcher.inspect(dock_hwnd)
            fs = info["result"]
            # Aviso de Windows: vale mientras esa misma ventana siga activa
            # y esté en el monitor del dock.
            if not fs and self._appbar_fs_hwnd:
                root = self._fs_watcher.foreground_root()
                if (root == self._appbar_fs_hwnd and self._fs_watcher.monitor_of(root)
                        == self._fs_watcher.monitor_of(dock_hwnd)):
                    fs = True
                    info["motivo"] = "aviso de Windows"
            info["oculto"] = self._hidden_fullscreen
            self._diag(" | ".join(f"{k}={v}" for k, v in info.items()) + f" | decisión={fs}")
        except Exception as exc:  # noqa: BLE001
            log_error("Error al revisar la pantalla completa", exc)
            return
        if fs is None:
            return
        if fs and not self._hidden_fullscreen:
            self._hidden_fullscreen = True
            self._collapse_now()
            self.hide()
        elif not fs and self._hidden_fullscreen:
            self._hidden_fullscreen = False
            self.show()

    def _collapse_now(self):
        self.close_category()
        self._stop_column_anim()
        self.expanded = False
        self.orb.expanded = False
        self.orb.update()
        self.panel.hide()
        self.column.hide()
        self._apply_geometry(self._target_rect(False))

    def _set_hide_on_fullscreen(self, value: bool):
        self.cfg["hide_on_fullscreen"] = value
        save_config(self.cfg)
        self._check_fullscreen()

    # ---------------- posición y geometría ----------------
    def _screen_for(self, pt: QPoint):
        return QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()

    def _initial_orb_pos(self) -> QPoint:
        pos = self.cfg.get("pos")
        if pos:
            pt = QPoint(int(pos[0]), int(pos[1]))
            center = pt + QPoint(ORB // 2, ORB // 2)
            if QGuiApplication.screenAt(center) is not None:
                return pt
        avail = QGuiApplication.primaryScreen().availableGeometry()
        return QPoint(avail.right() - ORB - 24, avail.top() + 160)

    def main_items(self):
        return [i for i in self.apps if not is_category(i)]

    def _cols_rows(self):
        n = len(self.main_items()) + 1  # +1 por el botón "+"
        cols = max(1, min(n, int(self.cfg.get("max_cols", 6))))
        rows = math.ceil(n / cols)
        return cols, rows

    def _panel_size(self) -> QSize:
        cols, rows = self._cols_rows()
        w = 2 * PAD + cols * BTN + (cols - 1) * SP
        h = 2 * PAD + rows * BTN + (rows - 1) * SP
        return QSize(w, h)

    def _orb_rect(self) -> QRect:
        return QRect(self.orb_global, QSize(ORB, ORB))

    def _panel_rect_global(self) -> QRect:
        size = self._panel_size()
        o = self.orb_global
        x = o.x() - GAP - size.width() if self._expand_left else o.x() + ORB + GAP
        y = o.y() + ORB - size.height() if self._expand_up else o.y()
        # Si es más bajo que el orbe, centrarlo verticalmente respecto al orbe
        if size.height() < ORB:
            y = o.y() + (ORB - size.height()) // 2
        return QRect(QPoint(x, y), size)

    def _column_items(self):
        items = [w for w in self.column.children() if isinstance(w, CategoryOrb)]
        items += [w for w in self.column.children() if isinstance(w, CategoryAddOrb)]
        return items

    def _column_positions_global(self, count: int):
        """Posición (global) de cada elemento de la columna, el primero junto al orbe."""
        o = self.orb_global
        step = CAT + CAT_SP
        cx = o.x() + (ORB - CAT) // 2
        cy = o.y() + (ORB - CAT) // 2
        d = self._col_dir
        out = []
        for i in range(count):
            if d == "down":
                out.append(QPoint(cx, o.y() + ORB + GAP + i * step))
            elif d == "up":
                out.append(QPoint(cx, o.y() - GAP - CAT - i * step))
            elif d == "right":
                out.append(QPoint(o.x() + ORB + GAP + i * step, cy))
            else:  # left
                out.append(QPoint(o.x() - GAP - CAT - i * step, cy))
        return out

    def orb_rect_for(self, cat: dict):
        items = self._column_items()
        for w, p in zip(items, self._column_positions_global(len(items))):
            if isinstance(w, CategoryOrb) and w.cat is cat:
                return QRect(p, QSize(CAT, CAT))
        return None

    def _column_size(self) -> QSize:
        k = len(self.categories()) + 1          # +1 por el botón "+"
        length = k * CAT + (k - 1) * CAT_SP
        return QSize(CAT, length) if self._col_dir in ("down", "up") else QSize(length, CAT)

    def _column_rect_global(self) -> QRect:
        k = len(self.categories()) + 1
        r = QRect()
        for p in self._column_positions_global(k):
            r = r.united(QRect(p, QSize(CAT, CAT)))
        return r

    def _choose_direction(self):
        center = self.orb_global + QPoint(ORB // 2, ORB // 2)
        avail = self._screen_for(center).availableGeometry()
        pref = self.cfg.get("cat_dir", "auto")
        k = len(self.categories()) + 1
        length = k * CAT + (k - 1) * CAT_SP
        if pref in ("down", "up", "right", "left"):
            self._col_dir = pref
        else:   # automática: abajo, o arriba si no cabe
            fits_down = self.orb_global.y() + ORB + GAP + length <= avail.bottom()
            fits_up = self.orb_global.y() - GAP - length >= avail.top()
            self._col_dir = "up" if (not fits_down and fits_up) else "down"
        # compatibilidad con código anterior
        self._column_up = self._col_dir == "up"
        self._expand_left = self._col_dir == "left"

    def sub_direction(self, b: QRect, size: QSize, avail: QRect) -> str:
        """Dirección del sub-dock según la preferencia y el espacio disponible.
        Siempre es perpendicular a la columna de categorías, para no tapar
        las demás categorías."""
        vertical_col = self._col_dir in ("down", "up")
        allowed = ("right", "left") if vertical_col else ("down", "up")
        pref = self.cfg.get("sub_dir", "auto")
        if pref in allowed:
            return pref
        if vertical_col:
            fits_right = b.right() + GAP + size.width() <= avail.right()
            fits_left = b.left() - GAP - size.width() >= avail.left()
            if fits_right:
                return "right"
            if fits_left:
                return "left"
            return "left" if b.center().x() > avail.center().x() else "right"
        fits_down = b.bottom() + GAP + size.height() <= avail.bottom()
        fits_up = b.top() - GAP - size.height() >= avail.top()
        if fits_down:
            return "down"
        if fits_up:
            return "up"
        return "up" if b.center().y() > avail.center().y() else "down"

    def _target_rect(self, expanded: bool) -> QRect:
        if not expanded:
            return self._orb_rect()
        return self._orb_rect().united(self._column_rect_global())

    def _apply_geometry(self, rect, place_items: bool = True):
        if not isinstance(rect, QRect):
            return
        self.setGeometry(rect)
        top_left = rect.topLeft()
        self.orb.move(self.orb_global - top_left)
        # La columna cubre toda la ventana: así los iconos pueden salir del orbe
        # sin recortarse. Sus zonas vacías son transparentes.
        self.column.setGeometry(QRect(QPoint(0, 0), rect.size()))
        self.orb.raise_()
        if place_items:
            self._layout_column()

    def _column_finals_local(self, items):
        top_left = self.geometry().topLeft()
        return [p - top_left for p in self._column_positions_global(len(items))]

    def _layout_column(self):
        items = self._column_items()
        for w, p in zip(items, self._column_finals_local(items)):
            w.move(p)

    def _stop_column_anim(self):
        if self._col_group is not None:
            try:
                self._col_group.stop()
            except RuntimeError:
                pass
            self._col_group = None
        for w in self._column_items():
            w.setGraphicsEffect(None)

    def _animate_to(self, rect: QRect):
        """Cambios de tamaño con el menú abierto: sin animar la ventana."""
        self._stop_column_anim()
        self._apply_geometry(rect)

    # ---------------- expandir / contraer ----------------
    def expand(self):
        if self.expanded:
            return
        self._stop_column_anim()
        self.expanded = True
        self.orb.expanded = True
        self.orb.update()
        self._choose_direction()
        # La ventana toma su tamaño final de una vez (redimensionar una ventana
        # en cada cuadro es lo que hace que la animación se vea trabada).
        self._apply_geometry(self._target_rect(True), place_items=False)
        self.column.show()
        items = self._column_items()
        finals = self._column_finals_local(items)
        origin = self.orb.pos() + QPoint((ORB - CAT) // 2, (ORB - CAT) // 2)
        starts = [origin for _ in items]           # todos salen desde el orbe
        self._col_group = animate_items(self, items, starts, finals, appear=True)

    def collapse(self):
        self.close_category()
        if not self.expanded:
            return
        self._stop_column_anim()
        self.expanded = False
        self.orb.expanded = False
        self.orb.update()
        items = self._column_items()
        starts = [w.pos() for w in items]
        origin = self.orb.pos() + QPoint((ORB - CAT) // 2, (ORB - CAT) // 2)
        finals = [origin for _ in items]

        def finish():
            self._col_group = None
            if not self.expanded:
                self.column.hide()
                for w in self._column_items():
                    w.setGraphicsEffect(None)
                self._apply_geometry(self._target_rect(False))

        self._col_group = animate_items(self, items, starts, finals, appear=False,
                                        on_done=finish, duration=190, stagger=14)

    def toggle(self):
        self.collapse() if self.expanded else self.expand()

    def _after_drag(self):
        self.orb_global = self.pos() + self.orb.pos()
        self.cfg["pos"] = [self.orb_global.x(), self.orb_global.y()]
        save_config(self.cfg)
        if self.expanded:
            self._choose_direction()
            self._animate_to(self._target_rect(True))
            QTimer.singleShot(ANIM_MS + 40, self._reposition_sub)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            if self.sub.isVisible():
                self.close_category()
            else:
                self.collapse()
        else:
            super().keyPressEvent(e)

    # ---------------- contenido del panel ----------------
    def iter_apps(self):
        """Todas las aplicaciones, incluidas las que están en categorías."""
        for item in self.apps:
            if is_category(item):
                yield from item["apps"]
            else:
                yield item

    def categories(self):
        return [i for i in self.apps if is_category(i)]

    def container_of(self, item: dict):
        if any(x is item for x in self.apps):
            return self.apps
        for cat in self.categories():
            if any(x is item for x in cat["apps"]):
                return cat["apps"]
        return None

    @staticmethod
    def _index(container: list, item: dict) -> int:
        for i, x in enumerate(container):
            if x is item:
                return i
        return -1

    def orb_for(self, cat: dict):
        for w in self.column.children():
            if isinstance(w, CategoryOrb) and w.cat is cat:
                return w
        return None

    def rebuild_panel(self):
        clear_grid(self.grid)
        self.orb.count = len(self.categories())
        self.rebuild_column()

    def rebuild_column(self):
        self._stop_column_anim()
        for w in list(self.column.children()):
            if isinstance(w, (CategoryOrb, CategoryAddOrb)):
                w.setParent(None)
                w.deleteLater()
        for cat in self.categories():
            w = CategoryOrb(cat, self, self.column)
            w.set_open(self.sub.isVisible() and self.sub.cat is cat)
            w.show()
        CategoryAddOrb(self, self.column).show()
        self._layout_column()

    def _changed(self):
        self.cfg["apps"] = self.apps
        save_config(self.cfg)
        self.rebuild_panel()
        if self.expanded:
            self._choose_direction()
            self._animate_to(self._target_rect(True))
        # Actualizar o cerrar el menú de la categoría abierta
        if self.sub.isVisible():
            if self.sub.cat is not None and any(c is self.sub.cat for c in self.categories()):
                self.sub.rebuild()
                self.sub.reposition()
            else:
                self.close_category()

    def _reposition_sub(self):
        if self.sub.isVisible():
            self.sub.reposition()

    def add_paths(self, paths, container=None, names=None):
        if container is None:
            container = self.apps
        known = {os.path.normcase(os.path.abspath(a["path"])) for a in self.iter_apps()}
        added = 0
        for path in paths:
            if not path:
                continue
            path = os.path.abspath(path.rstrip("/\\") or path)
            key = os.path.normcase(path)
            if key in known or not os.path.exists(path):
                continue
            known.add(key)
            name = (names or {}).get(key) or display_name(path)
            entry = {"path": path, "name": name, "icon": None, "ico": None}
            ensure_icon_cache(entry)   # guarda el icono original en formato .ico
            container.append(entry)
            added += 1
        if added:
            self._changed()
        return added

    def add_dialog(self, container=None):
        if IS_WIN:
            filt = "Aplicaciones (*.exe *.lnk *.bat *.cmd *.url);;Todos los archivos (*)"
            start = os.environ.get("ProgramFiles", "C:\\")
        elif IS_MAC:
            filt = "Aplicaciones (*.app);;Todos los archivos (*)"
            start = "/Applications"
        else:
            filt = "Todos los archivos (*)"
            start = str(Path.home())
        # DontResolveSymlinks: mantiene el acceso directo .lnk en vez de su destino
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Agregar aplicaciones", start, filt,
            options=QFileDialog.DontResolveSymlinks)
        if paths:
            self.add_paths(paths, container)
            self.expand()

    # ---------------- categorías ----------------
    def import_steam(self):
        dirs = find_steamapps_dirs()
        if not dirs:
            show_info(self, "No encontré la instalación de Steam.\n"
                            "Elige la carpeta de juegos (por ejemplo steamapps\\common).")
            start = r"C:\Program Files (x86)\Steam\steamapps\common" if IS_WIN else str(Path.home())
            folder = QFileDialog.getExistingDirectory(self, "Carpeta de juegos de Steam", start)
            if not folder:
                return
            dirs = steamapps_dirs_from(folder)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            games = steam_installed_games(dirs)
        finally:
            QApplication.restoreOverrideCursor()

        # Saltar los juegos que ya están en el dock
        have_ids, have_paths = set(), set()
        for a in self.iter_apps():
            have_paths.add(os.path.normcase(a["path"]))
            if a["path"].lower().endswith(".url"):
                m = STEAM_URL_RE.search(read_url_file(a["path"]).get("url", ""))
                if m:
                    have_ids.add(m.group(1))
        games = [g for g in games
                 if not (g["appid"] and g["appid"] in have_ids)
                 and not (g["exe"] and os.path.normcase(g["exe"]) in have_paths)]
        if not games:
            show_info(self, "No hay juegos de Steam nuevos para agregar.\n"
                            "Todos los juegos instalados ya están en el dock.")
            return

        dlg = SteamImportDialog(self, games, self.categories())
        if run_dialog(dlg) != QDialog.Accepted:
            return
        chosen, target = dlg.selected(), dlg.target_id()
        if target == SteamImportDialog.NEW:
            cat = {"type": "category", "id": uuid.uuid4().hex[:12], "name": "Steam",
                   "color": next_category_color(c.get("color") for c in self.categories()),
                   "apps": []}
            self.apps.append(cat)
        else:
            cat = next((c for c in self.categories() if c.get("id") == target), None)
            if cat is None:
                return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            paths, names = [], {}
            for g in chosen:
                try:
                    if g["appid"]:
                        path = create_steam_game_shortcut(g["appid"], g["name"], g.get("icon") or "")
                    else:
                        path = g["exe"]
                except OSError as exc:
                    log_error(f"No se pudo crear el acceso de {g['name']}", exc)
                    continue
                paths.append(path)
                names[os.path.normcase(os.path.abspath(path))] = g["name"]
            added = self.add_paths(paths, cat["apps"], names=names)
        finally:
            QApplication.restoreOverrideCursor()
        if target == SteamImportDialog.NEW and not added:
            self.apps.remove(cat)
            self._changed()
        if added:
            self.expand()
            QTimer.singleShot(ITEM_MS + 150, lambda: self.open_category(cat))
            show_info(self, f"Se agregaron {added} juego(s) a «{cat['name']}».")
    def new_category(self, move_entry=None):
        dlg = CategoryDialog(self, "Nueva categoría", "Nueva categoría",
                             next_category_color(c.get("color") for c in self.categories()))
        if run_dialog(dlg) != QDialog.Accepted:
            return None
        name, color = dlg.values()
        cat = {"type": "category", "id": uuid.uuid4().hex[:12], "name": name,
               "color": color, "apps": []}
        if move_entry is not None:
            src = self.container_of(move_entry)
            if src is not None:
                del src[self._index(src, move_entry)]
                cat["apps"].append(move_entry)
        self.apps.append(cat)
        self._changed()
        self.expand()
        QTimer.singleShot(ANIM_MS + 60, lambda: self.open_category(cat))
        return cat

    def open_category(self, cat: dict):
        if not self.expanded or self.orb_for(cat) is None:
            return
        if self.sub.isVisible() and self.sub.cat is not cat:
            self.sub.hide()
        self.sub.show_for(cat)
        self._mark_open_buttons()
        self._update_panel_overlap()

    def close_category(self):
        if self.sub.isVisible():
            self.sub.hide()
        self.sub.cat = None
        self._mark_open_buttons()
        self._update_panel_overlap()

    def toggle_category(self, cat: dict):
        if self.sub.isVisible() and self.sub.cat is cat:
            self.close_category()
        else:
            self.open_category(cat)

    def _mark_open_buttons(self):
        for w in self.column.children():
            if isinstance(w, CategoryOrb):
                w.set_open(self.sub.isVisible() and self.sub.cat is w.cat)

    def _update_panel_overlap(self):
        """Ya no existe la fila de apps sueltas: no hay nada que ocultar."""
        return

    def edit_category(self, cat: dict):
        dlg = CategoryDialog(self, "Editar categoría", cat["name"], cat.get("color") or "#FFFFFF")
        if run_dialog(dlg) == QDialog.Accepted:
            cat["name"], cat["color"] = dlg.values()
            self._changed()

    def set_category_color(self, cat: dict, hexcode: str):
        cat["color"] = hexcode
        self._changed()

    def pick_category_color(self, cat: dict):
        c = ask_color(self, QColor(cat.get("color") or "#FFFFFF"), f"Color de «{cat['name']}»")
        if c is not None:
            self.set_category_color(cat, c.name())

    def category_menu(self, cat: dict, global_pt: QPoint):
        is_open = self.sub.isVisible() and self.sub.cat is cat
        pos, count = self._sibling_pos(cat)
        m = QMenu(self)
        m.addAction("Cerrar" if is_open else "Abrir", lambda: self.toggle_category(cat))
        m.addAction("Agregar aplicación a esta categoría…", lambda: self.add_dialog(cat["apps"]))
        m.addSeparator()
        m.addAction("Editar nombre y color…", lambda: self.edit_category(cat))
        color_menu = m.addMenu(color_swatch(cat.get("color") or "#FFFFFF"), "Color")
        current = (cat.get("color") or "").lower()
        for label, hexcode in CAT_PALETTE:
            a = color_menu.addAction(color_swatch(hexcode), label,
                                     lambda h=hexcode: self.set_category_color(cat, h))
            a.setCheckable(True)
            a.setChecked(hexcode.lower() == current)
        color_menu.addSeparator()
        color_menu.addAction("Personalizado…", lambda: self.pick_category_color(cat))
        m.addSeparator()
        a = m.addAction("▲  Mover arriba", lambda: self.move_item(cat, -1))
        a.setEnabled(pos > 0)
        a = m.addAction("▼  Mover abajo", lambda: self.move_item(cat, 1))
        a.setEnabled(pos < count - 1)
        m.addSeparator()
        m.addAction("Eliminar categoría…", lambda: self.delete_category(cat))
        m.exec(global_pt)

    def move_to(self, entry: dict, target: list):
        src = self.container_of(entry)
        if src is None or src is target:
            return
        del src[self._index(src, entry)]
        target.append(entry)
        self._changed()

    def delete_category(self, cat: dict):
        idx = self._index(self.apps, cat)
        if idx < 0:
            return
        if cat["apps"]:
            others = [c for c in self.categories() if c is not cat]
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Question)
            box.setText(f"¿Eliminar la categoría «{cat['name']}»?\n"
                        f"Contiene {len(cat['apps'])} aplicación(es).")
            keep = box.addButton("Mover apps a otra categoría", QMessageBox.AcceptRole) if others else None
            drop = box.addButton("Eliminar también las apps", QMessageBox.DestructiveRole)
            box.addButton("Cancelar", QMessageBox.RejectRole)
            run_dialog(box)
            clicked = box.clickedButton()
            if keep is not None and clicked is keep:
                names = [c["name"] for c in others]
                choice, ok = ask_item(self, "Mover aplicaciones",
                                      "¿A qué categoría las movemos?", names)
                if not ok:
                    return
                others[names.index(choice)]["apps"].extend(cat["apps"])
            elif clicked is drop:
                for e in cat["apps"]:
                    delete_icon_files(e)
            else:
                return
        delete_icon_files(cat)
        del self.apps[self._index(self.apps, cat)]
        if self.sub.cat is cat:
            self.close_category()
        self._changed()

    # ---------------- acciones sobre aplicaciones ----------------
    def launch(self, entry: dict):
        try:
            launch_path(entry["path"])
        except FileNotFoundError:
            if ask_question(self, f"No se encuentra:\n{entry['path']}\n\n¿Quitarla del dock?"):
                self.remove(entry)
            return
        except OSError as exc:
            show_warning(self, f"No se pudo abrir «{entry['name']}»:\n{exc}")
            return
        if self.cfg.get("collapse_on_launch", True):
            self.collapse()

    def remove(self, entry: dict):
        container = self.container_of(entry)
        if container is None:
            return
        delete_icon_files(entry)
        del container[self._index(container, entry)]
        self._changed()

    def rename(self, item: dict):
        name, ok = ask_text(self, "Renombrar", "Nombre:", item["name"])
        if ok and name.strip():
            item["name"] = name.strip()
            self._changed()

    def change_icon(self, item: dict):
        filt = "Imágenes e iconos (*.ico *.png *.svg *.jpg *.jpeg *.bmp *.webp)"
        if IS_WIN:
            filt += ";;Usar el icono de un programa (*.exe *.dll *.lnk)"
        path, _ = QFileDialog.getOpenFileName(
            self, "Elegir icono", str(Path.home()), filt,
            options=QFileDialog.DontResolveSymlinks)
        if not path:
            return
        if is_category(item):
            dest = icons_dir() / f"cat_{item.get('id') or uuid.uuid4().hex[:12]}.ico"
        else:
            dest = _cache_name(item["path"], prefix="custom_")
        if save_icon_as_ico(path, dest):
            item["icon"] = str(dest)
            self._changed()
        else:
            show_warning(self, "No se pudo obtener un icono de ese archivo.")

    def refresh_icon(self, entry: dict):
        if entry.get("ico"):
            try:
                os.remove(entry["ico"])
            except OSError:
                pass
            entry["ico"] = None
        ensure_icon_cache(entry)
        self._changed()

    def export_icon(self, entry: dict):
        src = entry.get("icon") or entry.get("ico")
        if not src or not os.path.exists(src):
            ensure_icon_cache(entry)
            src = entry.get("ico")
        if not src or not os.path.exists(src):
            show_warning(self, "Este elemento no tiene un icono disponible.")
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Guardar icono", str(Path.home() / f"{entry['name']}.ico"),
            "Icono (*.ico)")
        if dest:
            if not dest.lower().endswith(".ico"):
                dest += ".ico"
            try:
                shutil.copyfile(src, dest)
            except OSError as exc:
                show_warning(self, f"No se pudo guardar:\n{exc}")

    def _hwnd(self) -> int:
        try:
            return int(self.winId())
        except (TypeError, ValueError):
            return 0

    def properties(self, entry: dict):
        path = entry["path"]
        if not os.path.exists(path):
            show_warning(self, f"No se encuentra:\n{path}")
            return
        self.collapse()
        try:
            show_properties(path, self._hwnd())
        except OSError as exc:
            show_warning(self, f"No se pudieron abrir las propiedades:\n{exc}")

    def launch_admin(self, entry: dict):
        try:
            run_as_admin(entry["path"], self._hwnd())
        except OSError as exc:
            show_warning(self, f"No se pudo abrir «{entry['name']}»:\n{exc}")
            return
        if self.cfg.get("collapse_on_launch", True):
            self.collapse()

    def reveal_target(self, entry: dict):
        target = shortcut_target(entry["path"])
        if target and os.path.exists(target):
            reveal_path(target)
        else:
            show_info(
                self,
                "Este acceso directo no apunta a un archivo local\n"
                "(puede ser una app de la Tienda o una dirección web).")

    def _sibling_pos(self, item: dict):
        """Posición del elemento entre los de su mismo tipo (apps o categorías)
        dentro de su lista, y cuántos hay."""
        container = self.container_of(item) or []
        sib = [i for i, x in enumerate(container) if is_category(x) == is_category(item)]
        idx = self._index(container, item)
        return (sib.index(idx) if idx in sib else -1), len(sib)

    def move_item(self, item: dict, delta: int):
        container = self.container_of(item)
        if container is None:
            return
        sib = [i for i, x in enumerate(container) if is_category(x) == is_category(item)]
        i = self._index(container, item)
        pos = sib.index(i)
        if 0 <= pos + delta < len(sib):
            j = sib[pos + delta]
            container[i], container[j] = container[j], container[i]
            self._changed()

    def app_menu(self, entry: dict, global_pt: QPoint):
        container = self.container_of(entry) or self.apps
        pos, count = self._sibling_pos(entry)
        exists = os.path.exists(entry["path"])
        is_lnk = entry["path"].lower().endswith(".lnk")
        m = QMenu(self)
        m.addAction("Abrir", lambda: self.launch(entry))
        if IS_WIN:
            a = m.addAction("Ejecutar como administrador", lambda: self.launch_admin(entry))
            a.setEnabled(exists)
        a = m.addAction("Abrir ubicación del archivo", lambda: reveal_path(entry["path"]))
        a.setEnabled(exists)
        if is_lnk and IS_WIN:
            a = m.addAction("Abrir ubicación del destino", lambda: self.reveal_target(entry))
            a.setEnabled(exists)
        m.addSeparator()
        m.addAction("Renombrar…", lambda: self.rename(entry))
        icon_menu = m.addMenu("Icono")
        icon_menu.addAction("Cambiar icono…", lambda: self.change_icon(entry))
        a = icon_menu.addAction("Restaurar icono original", lambda: self._reset_icon(entry))
        a.setEnabled(bool(entry.get("icon")))
        a = icon_menu.addAction("Volver a leer el icono del archivo", lambda: self.refresh_icon(entry))
        a.setEnabled(exists)
        icon_menu.addAction("Exportar icono (.ico)…", lambda: self.export_icon(entry))

        cat_menu = m.addMenu("Mover a categoría")
        for cat in self.categories():
            if cat["apps"] is container:
                continue
            cat_menu.addAction(color_swatch(cat.get("color") or "#FFFFFF"), cat["name"],
                               lambda c=cat: self.move_to(entry, c["apps"]))
        cat_menu.addSeparator()
        cat_menu.addAction("Nueva categoría…", lambda: self.new_category(move_entry=entry))

        m.addSeparator()
        a = m.addAction("◀  Mover antes", lambda: self.move_item(entry, -1))
        a.setEnabled(pos > 0)
        a = m.addAction("Mover después  ▶", lambda: self.move_item(entry, 1))
        a.setEnabled(pos < count - 1)
        m.addSeparator()
        m.addAction("Quitar del dock", lambda: self.remove(entry))
        if IS_WIN:
            m.addSeparator()
            a = m.addAction("Propiedades", lambda: self.properties(entry))
            a.setEnabled(exists)
        m.exec(global_pt)

    def _reset_icon(self, item: dict):
        custom = item.get("icon")
        if custom and Path(custom).parent == icons_dir():
            try:
                os.remove(custom)
            except OSError:
                pass
        item["icon"] = None
        self._changed()

    # ---------------- menú del orbe ----------------
    def orb_menu(self, global_pt: QPoint):
        m = QMenu(self)
        m.addAction("Nueva categoría…", lambda: self.new_category())
        m.addAction("Importar juegos de Steam…", self.import_steam)

        cols_menu = m.addMenu("Iconos por fila")
        group = QActionGroup(cols_menu)
        current = int(self.cfg.get("max_cols", 6))
        for n in range(2, 13):
            act = QAction(str(n), cols_menu, checkable=True)
            act.setChecked(n == current)
            act.triggered.connect(lambda _=False, n=n: self._set_cols(n))
            group.addAction(act)
            cols_menu.addAction(act)

        dir_menu = m.addMenu("Dirección de las categorías")
        g1 = QActionGroup(dir_menu)
        cur = self.cfg.get("cat_dir", "auto")
        for key in ("auto", "down", "up", "right", "left"):
            act = QAction(DIRECTIONS[key], dir_menu, checkable=True)
            act.setChecked(key == cur)
            act.triggered.connect(lambda _=False, k=key: self._set_direction("cat_dir", k))
            g1.addAction(act)
            dir_menu.addAction(act)
        self._choose_direction()
        sub_menu = m.addMenu("Dirección de los sub-menús")
        g2 = QActionGroup(sub_menu)
        allowed = ("auto", "right", "left") if self._col_dir in ("down", "up") else ("auto", "down", "up")
        cur = self.cfg.get("sub_dir", "auto")
        if cur not in allowed:
            cur = "auto"
        for key in allowed:
            act = QAction(DIRECTIONS[key], sub_menu, checkable=True)
            act.setChecked(key == cur)
            act.triggered.connect(lambda _=False, k=key: self._set_direction("sub_dir", k))
            g2.addAction(act)
            sub_menu.addAction(act)

        act = m.addAction("Contraer al abrir una app")
        act.setCheckable(True)
        act.setChecked(bool(self.cfg.get("collapse_on_launch", True)))
        act.toggled.connect(self._set_collapse_on_launch)

        if IS_WIN:
            act = m.addAction("Ocultar sobre apps en pantalla completa")
            act.setCheckable(True)
            act.setChecked(bool(self.cfg.get("hide_on_fullscreen", True)))
            act.toggled.connect(self._set_hide_on_fullscreen)
            a = m.addAction("Diagnóstico de pantalla completa (30 s)…", self.start_diagnostic)
            a.setEnabled(self._fs_watcher is not None)

            act = m.addAction("Iniciar con Windows")
            act.setCheckable(True)
            act.setChecked(autostart_enabled())
            act.toggled.connect(self._toggle_autostart)

        m.addSeparator()
        a = m.addAction("Quitar todo (apps y categorías)", self._clear_all)
        a.setEnabled(bool(self.apps))
        m.addSeparator()
        m.addAction("Salir", QApplication.quit)
        m.exec(global_pt)

    def _set_direction(self, key: str, value: str):
        self.cfg[key] = value
        save_config(self.cfg)
        was_open = self.sub.cat if self.sub.isVisible() else None
        if self.expanded:
            self.close_category()
            self.expanded = False          # volver a abrir con la nueva dirección
            self._stop_column_anim()
            self.expand()
            if was_open is not None:
                QTimer.singleShot(ITEM_MS + 120, lambda: self.open_category(was_open))

    def _set_cols(self, n: int):
        self.cfg["max_cols"] = n
        self._changed()

    def _set_collapse_on_launch(self, value: bool):
        self.cfg["collapse_on_launch"] = value
        save_config(self.cfg)

    def _toggle_autostart(self, value: bool):
        try:
            set_autostart(value)
        except OSError as exc:
            show_warning(self, f"No se pudo cambiar el inicio automático:\n{exc}")

    def _clear_all(self):
        if ask_question(self, "¿Quitar todas las aplicaciones y categorías del dock?"):
            for entry in list(self.iter_apps()):
                delete_icon_files(entry)
            for cat in self.categories():
                delete_icon_files(cat)
            self.apps.clear()
            self.close_category()
            self._changed()

    # ---------------- arrastrar y soltar ----------------
    @staticmethod
    def _local_paths(mime):
        """Archivos locales y enlaces steam:// (al arrastrar un juego desde Steam)."""
        items = []
        if mime.hasUrls():
            for u in mime.urls():
                if u.isLocalFile():
                    items.append(u.toLocalFile())
                elif u.scheme().lower() == "steam":
                    items.append(u.toString())
        if not items and mime.hasText():
            items += [m.group(0) for m in STEAM_URL_RE.finditer(mime.text())]
        return items

    def _materialize(self, items):
        """Convierte enlaces steam:// en accesos .url que el dock pueda guardar."""
        paths = []
        for it in items:
            if it.lower().startswith("steam://"):
                try:
                    p = create_steam_shortcut(it)
                except OSError:
                    p = None
                if p:
                    paths.append(p)
            else:
                paths.append(it)
        return paths

    def _set_drop_highlight(self, on: bool):
        self.orb.highlight = on
        self.orb.update()
        self.panel.setProperty("drop", "true" if on else "false")
        self.panel.style().unpolish(self.panel)
        self.panel.style().polish(self.panel)

    def _category_at(self, pos: QPoint):
        w = self.childAt(pos)
        while w is not None and w is not self:
            if isinstance(w, CategoryOrb):
                return w
            w = w.parentWidget()
        return None

    def dragEnterEvent(self, e):
        if self._local_paths(e.mimeData()):
            e.setDropAction(Qt.LinkAction)
            e.accept()
            self._set_drop_highlight(True)
            self.expand()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._local_paths(e.mimeData()):
            e.setDropAction(Qt.LinkAction)
            e.accept()
            target = self._category_at(e.position().toPoint())
            for w in self.column.children():
                if isinstance(w, CategoryOrb):
                    w.set_highlight(w is target)

    def _clear_cat_highlight(self):
        for w in self.column.children():
            if isinstance(w, CategoryOrb):
                w.set_highlight(False)

    def dragLeaveEvent(self, e):
        self._set_drop_highlight(False)
        self._clear_cat_highlight()

    def dropEvent(self, e):
        self._set_drop_highlight(False)
        self._clear_cat_highlight()
        items = self._local_paths(e.mimeData())
        if not items:
            return
        e.setDropAction(Qt.LinkAction)
        e.accept()
        # Soltar sobre una categoría la agrega a esa categoría
        target = self._category_at(e.position().toPoint())
        paths = self._materialize(items)
        if target is not None:
            cat = target.cat
            if self.add_paths(paths, cat["apps"]):
                self.open_category(cat)
        else:
            # Fuera de una categoría: preguntar dónde guardarlas (después del
            # arrastre, para no abrir un menú dentro de la operación de soltar)
            QTimer.singleShot(0, lambda: self._choose_category_for(paths))

    def _choose_category_for(self, paths):
        m = QMenu(self)
        title = m.addAction("Agregar a la categoría:")
        title.setEnabled(False)
        for cat in self.categories():
            m.addAction(color_swatch(cat.get("color") or "#FFFFFF"), cat["name"],
                        lambda c=cat: self._add_and_open(paths, c))
        m.addSeparator()
        m.addAction("Nueva categoría…", lambda: self._new_category_with(paths))
        m.exec(QCursor.pos())

    def _add_and_open(self, paths, cat: dict):
        if self.add_paths(paths, cat["apps"]):
            self.expand()
            QTimer.singleShot(ANIM_MS + 60, lambda: self.open_category(cat))

    def _new_category_with(self, paths):
        cat = self.new_category()
        if cat is not None:
            self._add_and_open(paths, cat)

# --------------------------------------------------------------------------
def main():
    QApplication.setApplicationName(APP_ID)
    QApplication.setOrganizationName(APP_ID)
    app = QApplication(sys.argv)
    app.setApplicationDisplayName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)

    dock = Dock()
    dock.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
