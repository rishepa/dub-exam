# -*- mode: python ; coding: utf-8 -*-
"""Сборка автономного исполняемого файла аналитической системы учёта и контроля прав доступа.

Запуск из корня репозитория::

    python -m PyInstaller --clean --noconfirm accessminer.spec

Результат: ``dist/accessminer.exe`` (Windows) или ``dist/accessminer`` (Linux).
Это один файл, внутри которого лежат интерпретатор Python и стандартная
библиотека, поэтому Python на машине пользователя не нужен.
"""

a = Analysis(
    ["packaging/entry.py"],
    pathex=["."],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Документация, тесты и отладчик в сборке не нужны.
    excludes=["doctest", "pydoc", "pydoc_data", "test", "unittest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="accessminer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="packaging/accessminer.ico",
)
