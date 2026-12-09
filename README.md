# MLBB Android Skin Patcher (Dev Environment)

Development environment untuk patcher skin Android (*Mobile Legends: Bang Bang*) yang mengadopsi arsitektur wrapper GUI Win32 + worker CLI JSON dari `acepatchindo`, dengan backend khusus **ADB + Unity AssetBundle (`dragon2017/assets`)** dan **Skin Glossary** (perpustakaan skin lokal yang di-upload user agar bisa dipakai ulang kapan saja).

## Struktur Proyek

```text
mlskinpatcher/
├── pyproject.toml                  # Konfigurasi Python 3.12 + entrypoint ml-worker
├── src/
│   ├── mlskinpatcher/
│   │   ├── models.py               # Schema manifest skin pack, device, receipt, result.json
│   │   ├── adb.py                  # Wrapper ADB (scan, pm path, pull/push/sha256)
│   │   ├── patcher.py              # Engine validasi pack, auto-backup, install & restore
│   │   ├── glossary.py             # Skin Glossary (upload folder/.zip, search, reuse, export)
│   │   └── cli.py                  # Worker CLI (protokol --work / --result)
│   └── gui/
│       └── ml_patcher_gui.cpp      # Stub GUI native Win32 C++17 (MinGW-w64)
├── scripts/
│   └── build_gui.py                # Build Windows GUI stub di Linux via MinGW-w64
├── packs/
│   └── example_skin_pack/          # Template manifest.json + placeholder bundle
└── tests/
    ├── test_patcher.py             # Unit test patcher & ADB (FakeDeviceFS)
    └── test_glossary.py            # Unit test Skin Glossary (folder/.zip, search, export)
```

## Setup & Perintah Pengembangan

```bash
cd /home/marenyole/Projects/mlskinpatcher
uv sync
```

### 1. Jalankan Unit Tests
```bash
uv run pytest -v
```

### 2. Skin Glossary (Upload Sekali, Pakai Ulang Kapan Saja)
User bisa meng-upload **folder skin** atau **arsip `.zip`** (baik yang sudah punya `manifest.json` maupun `.zip` mentah berisi `Art/android/...`, `Audio/android/...`, `UI/android/...`, `Document/android/...`). Worker akan otomatis memindai file aset, menghitung `sha256`, membuat `manifest.json`, dan menyimpannya ke `work/glossary/`.

```bash
# Upload skin pack (folder atau .zip) ke glossary
uv run ml-worker glossary add \
  --source /path/ke/alucard_obsidian.zip \
  --hero "Alucard" \
  --skin "Obsidian Blade" \
  --tag legend --tag fighter

# Lihat / cari daftar skin yang sudah tersimpan
uv run ml-worker glossary list
uv run ml-worker glossary list --hero Alucard
uv run ml-worker glossary list --search obsidian
uv run ml-worker glossary list --tag legend

# Pasang langsung ke HP Android dari glossary tanpa cari folder/zip lagi
uv run ml-worker install --pack-id alucard_obsidian_blade

# Export ulang pack dari glossary jadi .zip portabel, atau hapus dari glossary
uv run ml-worker glossary export --pack-id alucard_obsidian_blade --out /tmp/alucard.zip
uv run ml-worker glossary remove --pack-id alucard_obsidian_blade
```

### 3. Perintah Worker ADB Lainnya
```bash
# Cek runtime & ketersediaan ADB
uv run ml-worker self-test

# Validasi folder skin pack
uv run ml-worker validate-pack --pack packs/example_skin_pack

# Scan perangkat Android terhubung via USB Debugging
uv run ml-worker scan

# Simulasi (dry-run) atau install langsung dari folder
uv run ml-worker install --pack packs/example_skin_pack --dry-run
uv run ml-worker install --pack packs/example_skin_pack

# Pulihkan aset asli dari backup receipt
uv run ml-worker restore
```

### 4. Build Windows GUI Stub (dari Linux)
```bash
uv run python scripts/build_gui.py
# Output: build/ML-Android-Skin-Patcher.exe
```
