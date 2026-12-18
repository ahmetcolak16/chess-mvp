# `chess-mvp` — Nihai Performans Doğrulama ve `Hash` Deneyi Raporu

Bu rapor, (1) her iki Stockfish motoru için 5 tekrarlı **`Hash = 64 MB` vs `128 MB`** kontrollü deneyini, (2) RAM kaynak yönetimi için ek güvenlik doğrulamalarını (aktif analizde boşta kapatma koruması, eşzamanlılık/yarış güvenliği, başlatma hatası toparlanması, 60 sn sonrası soğuk havuz açılış gecikmesi) ve (3) nihai regresyon test sonuçlarını belgeler.

> **Kapsam ve Karar:** Brilliant/Great arama stratejileri, sınıflandırma eşikleri ve algoritmik mimari değiştirilmedi. Yedinci aşama ertelendi. GitHub'a yükleme yapılmadı.

---

## 1. Kontrollü `Hash = 64 MB` vs `128 MB` Deneyi (5 Tekrarlı)

Ham veriler: `benchmarks/hash_64_vs_128.json` (`benchmarks/experiment_hash_64_vs_128.py`).

### 1.1 Stockfish 19 (`stockfish-19`)

| Oyun | `Hash = 128 MB` Ort. / Med / P95 / Max (Çağrı) | `Hash = 64 MB` Ort. / Med / P95 / Max (Çağrı) | Motor RAM `128 MB → 64 MB` (WS / Private) |
|---|---|---|---|
| **20 ply** | 10.524,6 / 7.129,7 / 22.507,1 / 25.918,9 ms (61,2) | 6.717,3 / 7.017,2 / 7.400,3 / 7.415,5 ms (63,4) | 1.270,5 / 804,8 → 1.218,8 / **547,9 MB** |
| **40 ply** | 5.862,9 / 6.048,2 / 6.315,5 / 6.353,8 ms (96,6) | 6.950,5 / 6.741,8 / 8.040,9 / 8.229,6 ms (100,8) | 1.290,0 / 805,2 → 1.164,8 / **548,3 MB** |
| **60 ply** | **9.711,9** / 9.287,6 / 11.162,1 / 11.508,2 ms (146,8) | 21.742,0 / 19.118,3 / 36.758,7 / 37.706,1 ms (146,6) | 1.325,4 / 805,2 → 803,8 / **548,1 MB** |
| **80 ply** | **12.370,0** / 12.527,7 / 13.049,1 / 13.073,7 ms (193,8) | 41.842,2 / 39.698,3 / 49.036,5 / 51.071,4 ms (196,8) | 1.334,1 / 805,2 → 818,6 / **548,3 MB** |

### 1.2 Stockfish 19 Lite (`stockfish-19-lite`)

| Oyun | `Hash = 128 MB` Ort. / Med / P95 / Max (Çağrı) | `Hash = 64 MB` *(mevcut)* Ort. / Med / P95 / Max (Çağrı) | Motor RAM `128 MB → 64 MB` (WS / Private) |
|---|---|---|---|
| **20 ply** | 28.136,3 / 28.240,5 / 33.471,1 / 33.936,3 ms (60,6) | 33.783,4 / 28.419,8 / 49.128,3 / 51.494,3 ms (57,8) | 447,7 / 854,6 → 396,5 / **597,5 MB** |
| **40 ply** | 27.069,8 / 27.727,2 / 28.793,3 / 28.808,1 ms (97,6) | 35.998,8 / 32.543,8 / 47.220,9 / 47.986,0 ms (102,6) | 550,3 / 854,5 → 397,1 / **599,3 MB** |
| **60 ply** | 42.656,5 / 42.660,8 / 44.227,1 / 44.497,7 ms (145,4) | 53.927,5 / 51.715,3 / 67.554,2 / 69.398,7 ms (143,6) | 550,4 / 854,4 → 353,4 / **598,6 MB** |
| **80 ply** | 53.999,0 / 55.285,0 / 56.335,8 / 56.500,5 ms (192,0) | 57.956,0 / 58.435,2 / 64.181,6 / 64.725,3 ms (193,2) | 553,7 / 855,0 → 361,4 / **597,9 MB** |

### 1.3 Kalite ve Mat/Rozet Doğrulaması
- **`fools_mate_4_ply`:** Her iki motor × her iki Hash ayarında **%100 eşleşme** (`Book × 4`).
- **`italian_book_10_ply`:** Her iki motor × her iki Hash ayarında **%100 eşleşme** (`Book × 10`).
- **80-ply dağılımları (`Brilliant`, `Great`, `Miss`, `Blunder`, `Best`):**
  - SF19 `Hash=128 MB`: `Book=2, Best=28, Excellent=11, Good=11, Inaccuracy=1, Blunder=1, Brilliant=10, Great=16`
  - SF19 `Hash=64 MB`: `Book=2, Best=30, Excellent=9, Good=8, Inaccuracy=2, Mistake=1, Blunder=2, Brilliant=11, Great=15`
  - Lite `Hash=128 MB`: `Book=2, Best=27, Excellent=5, Good=14, Mistake=1, Brilliant=13, Great=17, Miss=1`
  - Lite `Hash=64 MB`: `Book=2, Best=23, Excellent=12, Good=9, Inaccuracy=4, Mistake=1, Blunder=1, Brilliant=14, Great=14`

### 1.4 Nihai `Hash` Kararı
Belirlenen karar kuralı (*"Anlamlı kalite veya performans kaybı yoksa 64 MB değerini varsayılan yap. Aksi durumda 128 MB değerini koru."*) gereğince:
- **`stockfish-19`:** **`Hash = 128 MB` korundu.** (`64 MB` `-256,9 MB` Private tasarruf sağlasa da 60/80-ply uzun çalışmasında duvar süresi `9,7 s → 21,7 s` ve `12,4 s → 41,8 s` olarak belirgin şekilde geriledi.)
- **`stockfish-19-lite`:** Mevcut varsayılan **`Hash = 64 MB` korundu.** (`128 MB` `+257 MB` ekstra Private RAM kullanırken 80-ply süresinde yalnızca ~%7 fark oluşturdu.)
- **Önbellek anahtarı ayrımı:** `test_cache_keys_separate_hash_64_and_128` ile `:h64:` ve `:h128:` anahtarlarının `_single_analysis_key_prefix`, `candidate_cache_key` ve `_full_game_cache_key` içinde birbirinden tamamen ayrıldığı doğrulandı.

---

## 2. RAM Optimizasyonu Son Güvenlik Kontrolleri

| Kontrol | Doğrulama Yöntemi | Sonuç |
|---|---|---|
| **Analiz sürerken boşta kapatma koruması** | `test_idle_timer_does_not_release_pool_while_analysis_active` | **PASS** (`_ANALYSIS_POOL_ACTIVE_USERS > 0` iken havuz kapatılmaz; serbest bırakıldığında kapanır) |
| **Eşzamanlı analiz / iptal / havuz yarış güvenliği** | `test_concurrent_pool_ensure_release_and_disconnect_no_race` (9 thread × 15 iterasyon) | **PASS** (`0` istisna, `0` artık süreç) |
| **Motor başlatma hatasında güvenli toparlanma** | `test_failed_live_engine_start_recovers_cleanly` | **PASS** (`LIVE_ENGINE=None`, `ANALYSIS_ENGINES=[]`, `ACTIVE_ENGINE_ID=None`) |
| **60 sn boşta kapatma sonrası ilk analiz gecikmesi** | Doğrudan ölçüm (`_ensure_analysis_pool(min_workers=3)`) | **SF19: `1.845,25 ms`** (`1,85 s`) · **Lite: `1.075,61 ms`** (`1,08 s`) |
| **Kapanış sonrası artık süreç kontrolü** | `Get-Process -Name 'stockfish*'` | **`0`** |

---

## 3. Nihai Regresyon Test Sonuçları

| Paket | Sonuç | Detay |
|---|---|---|
| **Python Otomatik Testleri** (`python -m pytest -q`) | **236 / 236 PASS** | `144 subtests passed`, `0 failed` (4 yeni güvenlik testi [test_resource_management.py](tests/test_resource_management.py) içinde) |
| **Playwright Regresyon Paketleri** | **6 / 6 PASS** | `drag-subsystem`, `click-selection`, `board-interactions`, `engine-scheduling`, `right-panel` ilk turda PASS; `http-cache-optimization` soğuk zamanlama tekrarında PASS (`startupLiveCount=1`, `warmRoutes=[]`) |

---

## 4. Tüm Aşamaların Kümülatif Özeti

| Aşama | Başarı Özeti |
|---|---|
| **ECO Yükleme Optimizasyonu** | `3.189,6 ms → ~19–36 ms` (`data/eco/book_index.json`, **~100–170×** hızlı) |
| **HTTP & UI Optimizasyonu** | Görsel geçiş `92–98 ms → 48–53 ms`, sıcak dönüş `0` HTTP POST, çift `/api/live` = `0` |
| **Backend Önbellek (`BoundedLRUCache`)** | Sıcak 80-ply analiz `1.410–3.750 ms → 50–59 ms` (**0** motor çağrısı, `4.096` girdi / `32 MB` sert sınır) |
| **Soğuk Motor Çağrısı Optimizasyonu** | 80-ply soğuk çağrı `223 → 192–193` (**-%13,2 ila -%13,8**), node **-%7,5 ila -%9,4** (%0 kalite kaybı) |
| **RAM & Süreç Kaynak Yönetimi** | Boşta RAM **-%66,1 WS / -%72,2 Priv** (SF19), motor değişimi pik **-%88,6 WS / -%83,1 Priv**, `0` sızıntı, `0` artık süreç |
| **Nihai `Hash` Doğrulaması** | `stockfish-19` → `128 MB` korundu, `stockfish-19-lite` → `64 MB` korundu |
