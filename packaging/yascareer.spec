# PyInstaller spec: one frozen app per OS from the unchanged web app (src/yascareer + static UI).
# Build: uv run pyinstaller --noconfirm --distpath dist-desktop --workpath build-desktop packaging/yascareer.spec
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/yascareer/__init__.py").read_text())[1]
ICON = str(ROOT / "src/yascareer/static/icons/icon-512.png")

# File types the app really imports: CV (PDF/TXT/MD) and JSON backup restore.
DOC_TYPES = [
    {"CFBundleTypeName": "PDF document", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
     "LSItemContentTypes": ["com.adobe.pdf"]},
    {"CFBundleTypeName": "Text document", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
     "LSItemContentTypes": ["public.plain-text"]},
    {"CFBundleTypeName": "Markdown document", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
     "LSItemContentTypes": ["net.daringfireball.markdown"]},
    {"CFBundleTypeName": "JSON backup", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
     "LSItemContentTypes": ["public.json"]},
]
# Markdown has no system-declared UTI on every macOS release; import it so the type is matched.
IMPORTED_UTIS = [{
    "UTTypeIdentifier": "net.daringfireball.markdown",
    "UTTypeDescription": "Markdown document",
    "UTTypeConformsTo": ["public.plain-text"],
    "UTTypeTagSpecification": {"public.filename-extension": ["md", "markdown"],
                               "public.mime-type": ["text/markdown"]},
}]

a = Analysis(
    [str(ROOT / "packaging/entry.py")],
    pathex=[str(ROOT / "src")],
    datas=collect_data_files("yascareer"),  # static UI + SQL migrations
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("webview")
    + collect_submodules("yascareer"),
    excludes=["tkinter", "pytest", "ruff"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="YasCareer", console=False,
          icon=ICON)
coll = COLLECT(exe, a.binaries, a.datas, name="YasCareer")
if sys.platform == "darwin":
    app = BUNDLE(
        coll, name="YasCareer.app", icon=ICON, bundle_identifier="app.yasoralabs.yascareer",
        version=VERSION,
        info_plist={
            "CFBundleName": "YasCareer", "CFBundleDisplayName": "YasCareer",
            "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "11.0",
            "CFBundleDocumentTypes": DOC_TYPES, "UTImportedTypeDeclarations": IMPORTED_UTIS,
        },
    )
