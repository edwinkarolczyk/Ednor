"""One product version for the UI, portable Windows build and exported previews."""
from __future__ import annotations

from pathlib import Path

APP_VERSION = "1.2.0"


def icon_path(extension: str) -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / f"ednor.{extension}"


def version_resource() -> str:
    version = tuple(map(int, APP_VERSION.split("."))) + (0,)
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={version!r}, prodvers={version!r}, mask=0x3f,
                   flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904b0', [
      StringStruct('FileDescription', 'Ednor'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', 'Ednor'),
      StringStruct('OriginalFilename', 'Ednor.exe'),
      StringStruct('ProductName', 'Ednor'),
      StringStruct('ProductVersion', '{APP_VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--windows-resource", type=Path)
    args = parser.parse_args()
    if args.windows_resource:
        args.windows_resource.write_text(version_resource(), encoding="utf-8")
    else:
        print(APP_VERSION)
