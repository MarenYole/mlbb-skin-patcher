# MLBB Android Skin Patcher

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

### 3. Grup Role Hero MLBB (`Jungle`, `Mid Laner`, `Gold Laner`, `EXP Laner`, `Roamer`)
Skin di glossary dapat dikelompokkan berdasarkan 5 role hero Mobile Legends: `jungle`, `mid_laner`, `gold_laner`, `exp_laner`, dan `roamer` (mendukung multi-role untuk hero flex serta deteksi otomatis 134 hero MLBB + codename internal saat upload maupun massal). Data grup disimpan sinkron di `work/glossary/groups.json`.

- **Di GUI (`ML-Android-Skin-Patcher.exe`)**:
  - Gunakan tab filter role (`Semua`, `Jungle`, `Mid Laner`, `Gold Laner`, `EXP Laner`, `Roamer`) di panel Skin Glossary.
  - Gunakan tombol **`Menu Grup`** di toolbar, tombol **`Grup Role  v`** di panel detail, atau **klik kanan** pada baris skin untuk mengatur grup role secara manual maupun menjalankan **`Auto-Grup Semua Hero (Role MLBB)`**.
- **Di CLI**:
```bash
# Lihat semua grup role & jumlah skin
uv run ml-worker glossary group list

# Auto-kelompokkan seluruh skin di glossary sesuai 5 role hero MLBB
uv run ml-worker glossary group auto
uv run ml-worker glossary group auto --overwrite

# Tambahkan atau keluarkan skin ke/dari grup role secara manual
uv run ml-worker glossary group add --group jungle --pack-id alucard_obsidian_blade
uv run ml-worker glossary group add --group "mid laner" --pack-id kagura_exorcist
uv run ml-worker glossary group add --group exp_laner --selected
uv run ml-worker glossary group remove --group jungle --pack-id alucard_obsidian_blade

# Filter daftar, pilih semua skin dalam grup untuk batch, atau install langsung per grup
uv run ml-worker glossary list --group jungle
uv run ml-worker glossary select --group gold_laner
uv run ml-worker install --group roamer
```

### 4. Auto-Convert Android -> iPhone / iOS (`.zip`)
Konversi otomatis skin pack Android (satuan, batch terpilih, maupun seluruh grup role) menjadi paket iOS Metal (`BuildTarget.iOS`, remap 3 ShaderVariants CAB MLBB Android -> iOS, rewrite `/android/` -> `/ios/`, transcode tekstur ETC1/DXT/Crunched -> `ETC2_RGBA8`, salin audio `.bnk`, verifikasi biner ketat, dan export `.zip` siap ekstrak ke `Documents/dragon2017/assets/`).

- **Di GUI (`ML-Android-Skin-Patcher.exe`)**:
  - Klik tombol **`Convert iOS  v`** di panel detail, pilih **`Auto-Convert Grup -> iOS (.zip)`** di `Menu Grup`, atau **klik kanan** baris skin -> `Auto-Convert Skin Ini -> iOS (.zip)`.
- **Di CLI**:
```bash
# Convert 1 skin dari glossary -> ZIP iPhone/iOS
uv run ml-worker convert-ios --pack-id ling_edras --out work/ios_exports/ling_edras_ios.zip

# Convert seluruh skin yang dicentang di batch queue atau seluruh 1 grup role -> ZIP iOS
uv run ml-worker convert-ios --selected --allow-override
uv run ml-worker convert-ios --group jungle --allow-override --out work/ios_exports/jungle_ios.zip
```

### 5. Perintah Worker ADB Lainnya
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

### 6. Build Windows GUI & Release Bundle
```bash
# Build GUI Windows (.exe) saja (Linux / Windows MinGW-w64)
uv run python scripts/build_gui.py
# Output: build/ML-Android-Skin-Patcher.exe

# Build paket portable Windows lengkap (GUI .exe + PyInstaller ml-worker.exe + ZIP + SHA256SUMS)
uv run --with pyinstaller python scripts/build_release.py
# Output: dist/ML-Android-Skin-Patcher-win64.zip
```

Workflow GitHub Actions (`.github/workflows/build-release.yml`) otomatis menjalankan unit test di Linux dan membangun bundle portable Windows (`ML-Android-Skin-Patcher.exe` + `ml-worker.exe`) pada setiap push ke `main` serta mempublikasikan GitHub Release otomatis saat tag `v*` di-push.
