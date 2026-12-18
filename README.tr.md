# chess-mvp — Yerel Stockfish Satranç Analiz Platformu

[![CI](https://github.com/ahmetcolak16/chess-mvp/actions/workflows/ci.yml/badge.svg)](https://github.com/ahmetcolak16/chess-mvp/actions/workflows/ci.yml)

**Türkçe** | [English](README.md)

**chess-mvp**, yerel olarak çalışan **Stockfish 19** (native) ve **Stockfish 19 Lite** (Node.js WASM) destekli, tarayıcı tabanlı bir satranç analiz platformudur. Bulut kuyruğu, hesap veya abonelik gerektirmeden tamamen kendi bilgisayarınızda çalışır; gerçek zamanlı çoklu-PV motor değerlendirmesi, deterministik ECO açılış tanıma, etkileşimli varyant incelemesi ve **Brilliant** ile **Great** dahil 10 kategorilik projeye özgü hamle sınıflandırma sistemi sunar.

> **Sorumluluk Reddi:** `chess-mvp`, **Ahmet Çolak** tarafından geliştirilen bağımsız bir açık kaynak projesidir. Chess.com veya Lichess ile herhangi bir resmi bağlantısı, ortaklığı veya onayı bulunmamaktadır.

![Ana Oyun Analizi ve Hamle Sınıflandırması](docs/images/move-classification.png)

---

## Hızlı Kurulum

### Sistem Gereksinimleri ve Desteklenen İşletim Sistemleri

- **Doğrulanmış İşletim Sistemi:** Windows 10 / 11 (64-bit). _(Linux ve macOS henüz doğrulanmamıştır; `install-engines.ps1` bir Windows PowerShell scriptidir.)_
- **Python:** **Python 3.11+** önerilir (`Python 3.14.3` ile doğrulandı; çalışma zamanı `app.py` + `chess==1.11.2` en az Python `3.8+`, test ve geliştirme paketi `requirements-dev.txt` Python `3.11+` gerektirir).
- **Node.js (isteğe bağlı):** Yalnızca **Stockfish 19 Lite** (WASM) motorunu kullanmak için gereklidir.
- **İlk Kurulumda İnternet Bağlantısı:** Çalışma zamanı Python bağımlılıklarının ve resmi Stockfish motorlarının indirilmesi için tek seferlik internet bağlantısı gerekir (~90 MB ilk çalışma zamanı indirmesi; `requirements-dev.txt` içindeki geliştirme bağımlılıkları ek indirme gerektirebilir).

### Adım Adım Kurulum (Windows PowerShell)

```powershell
# 1. Sanal ortam oluşturun ve etkinleştirin
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Çalışma zamanı bağımlılıklarını kurun
pip install -r requirements.txt

# 3. Stockfish 19 ve Stockfish 19 Lite motorlarını resmi kaynaklardan SHA-256 doğrulamasıyla indirin
.\install-engines.ps1

# 4. Yerel sunucuyu başlatın
python app.py
```

Tarayıcınızdan **`http://127.0.0.1:8765`** adresini açın.

Uygulamayı ve tüm motor süreçlerini temiz biçimde kapatmak için terminalde `Ctrl+C` tuşlayın veya `.\stop-servers.ps1` komutunu çalıştırın.

> **Motor dosyaları neden GitHub deposunda bulunmuyor?**
> Stockfish çalıştırılabilir dosyaları büyük boyutludur (~105 MB açılmış) ve GPL-3.0 lisanslıdır. Kaynak paket boyutunu küçük (~5 MB) tutmak için motor binary dosyaları depoya dahil edilmez; `install-engines.ps1` resmi `sf_19` ve `stockfish.js v19.0.0` sürümlerini doğrudan HTTPS üzerinden indirir ve çıkartmadan/çalıştırmadan önce kesin bayt boyutu ile **SHA-256** doğrulaması yapar.

---

## Özellikler

Aşağıdaki özelliklerin tamamı üretim kaynak kodundan doğrulanmıştır:

- **Çift Motor Desteği:** Yerel **Stockfish 19** (`x86-64`) ile **Stockfish 19 Lite** (`stockfish.js v19.0.0` Node.js WASM) arasında canlı geçiş.
- **PGN ve Özel FEN Analizi:** Standart PGN oyunlarının yanı sıra `[SetUp "1"]` ve `[FEN "..."]` başlıklarıyla özel başlangıç pozisyonlarının analizi.
- **Chess.com PGN Desteği:** Chess.com PGN dışa aktarımlarını tanır ve isteğe bağlı olarak doğrulanmış `images.chesscomfiles.com` oyuncu avatarlarını çözer.
- **Gerçek Zamanlı Canlı Değerlendirme:** Server-Sent Events (`/api/live`) akışıyla dikey değerlendirme çubuğu, puan/mat göstergesi, derinlik ve en iyi devam yolu (PV) anlık güncellenir.
- **10 Kategorilik Hamle Sınıflandırması:** Özgün Premium SVG rozetleriyle **Brilliant**, **Great**, **Best**, **Excellent**, **Good**, **Book**, **Inaccuracy**, **Mistake**, **Blunder** ve **Miss** sınıflandırmaları.
- **Deterministik ECO Açılış Tanıma:** 3.810 Lichess ECO açılışı (5.478 indekslenmiş pozisyon) SHA-256 doğrulamalı önceden derlenmiş JSON indeksinden yüklenir; bozulma/eksiklik durumunda otomatik TSV geri dönüşü vardır.
- **Etkileşimli Tahta ve Varyant Analizi:** Sürükle-bırak ve tıklayarak hamle oynama, yasal hamle göstergeleri, sağ tık kare/ok işaretlemeleri, tahta yönü değiştirme, piyon terfisi (alt terfi dahil) ve satır içi varyant incelemesi.
- **Özgün Ses ve Görsel Varlıklar:** Matematiksel sentez ahşap satranç sesleri (hamle, taş alma, rok, şah), Lichess Cburnett SVG taşları, Poly Haven CC0 ahşap dokuları ve sade masaüstü tarayıcı arayüzü.
- **Kaynak Bilinçli Yerel Motor Yönetimi:** Gecikmeli analiz havuzu başlatma, 60 saniye boşta kalınca analiz işçilerini otomatik kapatma, sınırlı thread-safe LRU önbellek ve çakışmasız motor değişimi.

### Oyun Ortası Analiz Görünümü

![Oyun Ortası Analiz Görünümü](docs/images/main-analysis.png)

---

## Teknik Mimari

- **Arka Uç (Backend):** Python standart kütüphanesi (`ThreadingHTTPServer`) + `python-chess` üzerinden Stockfish UCI iletişimi.
- **Ön Yüz (Frontend):** Harici çerçeve, npm çalışma zamanı bağımlılığı veya CDN kullanmayan saf JavaScript (`index.html`, `board-interactions.js`), HTML ve CSS.
- **İletişim:** JSON HTTP POST uç noktaları (`/api/pgn`, `/api/position`, `/api/analyse`, `/api/classify`, `/api/game`, `/api/connect`, `/api/game/cancel`) + SSE akışı (`/api/live`, `/api/game/stream`).
- **Önbellekler ve Motor Havuzu:** İstemci tarafında `AbortController` iptalli 256 girdilik LRU önbellekleri + sunucu tarafında thread-safe `BoundedLRUCache` (`4.096` girdi / `32 MB` sınır) + gecikmeli 3 işçili analiz havuzu (`Stockfish 19`: `Threads=2, Hash=128 MB`) ve ayrı canlı motor.

```mermaid
flowchart LR
    UI["Tarayıcı Arayüzü (Vanilla JS / HTML / CSS)"] -->|"HTTP POST + SSE (127.0.0.1:8765)"| HTTP["Python ThreadingHTTPServer (app.py)"]
    HTTP -->|"Host/Origin & 2 MB Doğrulama"| API["API ve İstek Yaşam Döngüsü"]
    API -->|"SHA-256 Doğrulamalı İndeks"| ECO["ECO Açılış İndeksi (data/eco/book_index.json)"]
    API -->|"Thread-Safe 4.096 / 32 MB"| CACHE["BoundedLRUCache"]
    API -->|"Ayrılmış UCI"| LIVE["LIVE_ENGINE (1 süreç)"]
    API -->|"Gecikmeli 3 İşçili Havuz (60 sn boşta kapatma)"| POOL["ANALYSIS_ENGINES (UCI)"]
```

Ayrıntılı bileşen ve veri akışı için bkz. [docs/architecture.md](docs/architecture.md).

---

## Algoritmik Çalışmalar: Brilliant ve Great Sınıflandırması

Hamle sınıflandırması, projeye özgü beklenen puan lojistik modeli (`ep-logistic-160-v1`), çok aşamalı Stockfish MultiPV doğrulaması ve oyun bazlı düğüm bütçesi (`GameExtraBudget`) ile çalışır:

- **Brilliant:** Statik değişim değerlendirmesi (SEE) tabanlı feda tespiti, gerektiğinde 2 aramalı taktiksel geri-alma doğrulaması (`RecoveryAnalysis`) ve `500.000` düğümlük ortak kök MultiPV kalite doğrulaması (`brilliant_quality_decision`).
- **Great:** İki kapılı kararlılık modeli (`opportunity` fırsat artışı veya `criticalMove` kritik fark kapısı), iki MultiPV=3 bütçesi (`50.000` ve `100.000` düğüm; veya mevcut tamamlanmış `500.000` düğümlük MultiPV=3 sonucunun yeniden kullanımı) ve sıradan geri-alma filtresi.
- **Mat Kaybı ve Miss:** Mat geçiş değerlendirmesi ve yeni rakip matlarına karşı sınırlı MultiPV doğrulaması.

> Bu kurallar `chess-mvp`'ye özgü özgün sezgisellerdir ve Chess.com'un özel sınıflandırma algoritmalarının birebir karşılığı olduğu **iddia edilmez**. Ayrıntılar için bkz. [docs/classification.md](docs/classification.md).

---

## Performans Özeti

Ölçümler farklı optimizasyon aşamalarında **Intel Core i5-12450H (8 çekirdek / 12 mantıksal), 7,73 GB RAM, Windows 11 64-bit, Python 3.14.3, Node.js v22.22.1** donanımında **Stockfish 19** (`W=3, T=2, Hash=128 MB`) ve **Stockfish 19 Lite** (`W=3, Hash=64 MB`) ayarlarıyla alınmıştır. Sonuçlar farklı donanımlarda değişiklik gösterebilir.

| Optimizasyon Alanı                                    |                       Önce |                      Sonra | Değişim / Not                                                                 |
| ----------------------------------------------------- | -------------------------: | -------------------------: | ----------------------------------------------------------------------------- |
| **ECO İndeks Yükleme** (`load_book_moves`)            |                 3.189,6 ms |           **18,8–61,2 ms** | ~52–170× hızlı (`book_index.json`, 5.478 pozisyon)                            |
| **Arayüz Hamle Geçişi (50 soğuk / 50 sıcak)**         |             92,1 / 98,5 ms |         **52,9 / 47,8 ms** | -%42,5 / -%51,5 görsel gecikme; analizli sıcak dönüş = **0 HTTP POST**        |
| **Hamle Başına HTTP POST (soğuk / sıcak seri)**       |                3,96 / 4,00 |            **1,34 / 0,72** | -%66,2 / -%82,0; çift `/api/live` = **0**                                     |
| **Sıcak 80-Ply Tekrar Analizi (SF19 / Lite)**         |           1.410 / 3.750 ms |         **58,9 / 50,3 ms** | **24× / 75× hızlı**, **0** Stockfish çağrısı                                  |
| **Soğuk 80-Ply Motor Çağrısı (SF19 / Lite, 5× ort.)** |              223,0 / 222,8 |          **192,2 / 193,4** | -%13,8 / -%13,2 çağrı (-%9,4 / -%7,5 düğüm), kritik fikstürlerde gerileme yok |
| **Boşta RAM — Stockfish 19 (WS / Private)**           |   1.257 / 829 MB (4 süreç) | **426 / 230 MB (1 süreç)** | **-%66,1 WS / -%72,2 Private**; hazır olma `1.820 → 506 ms`                   |
| **Motor Değişimi Pik RAM (`SF19 → Lite`)**            | 1.657 / 1.160 MB (7 süreç) | **188 / 196 MB (1 süreç)** | **-%88,6 WS / -%83,1 Private**                                                |
| **Aktif 80-Ply Tam Oyun Pik RAM (SF19)**              |             1.394 / 850 MB |             1.425 / 854 MB | Hız ve kalite için `W=3, T=2, Hash=128 MB` bilinçli korundu                   |

Ayrıntılı tablolar ve metodoloji için bkz. [docs/performance.md](docs/performance.md) ve [FINAL_PERFORMANCE_VALIDATION.md](FINAL_PERFORMANCE_VALIDATION.md).

---

## Test ve Güvenilirlik

- **Python Otomatik Testleri:** **242 başarılı test** (`174 başarılı alt test`, `0 başarısız`).
- **Python Üretim Kapsamı (`app.py`, `Coverage.py 7.18.0`, hariç tutma yok):** **%83,75 satır kapsamı**, **%74,87 dal kapsamı** (%81,10 birleşik). `scripts/build_eco_index.py`: %93,0 birleşik.
- **Playwright Tarayıcı Regresyonları:** **6 test paketi**, art arda 5 tam turda **30 / 30 PASS** (0 kararsızlık, 0 JS konsol hatası).

```powershell
# Geliştirme ve test bağımlılıklarını kurun
pip install -r requirements-dev.txt

# 242 Python testinin tamamını çalıştırın
python -m pytest -q
```

Playwright komutları ve alt sistem kapsamları için bkz. [docs/testing.md](docs/testing.md).

---

## Güvenlik ve Gizlilik

- **Yalnızca Yerel Loopback Erişimi:** Sunucu yalnızca `127.0.0.1:8765` adresine bağlanır (`SingleInstanceHTTPServer`).
- **HTTP İstek Doğrulaması:** DNS rebinding ve siteler arası POST saldırılarına karşı `Host`, `Origin` ve `Sec-Fetch-Site` kontrolü; `Transfer-Encoding` ve geçersiz/negatif/çelişkili `Content-Length` reddi; `2 MB` istek boyutu sınırı ve JSON nesne doğrulaması.
- **Statik Dosya ve Avatar Güvenliği:** `.resolve()` ile path traversal koruması; PGN ve API avatarları için katı `https://images.chesscomfiles.com` izin listesi; ön yüzde `0` `innerHTML`/`eval` kullanımı.
- **SHA-256 Motor Doğrulaması:** `install-engines.ps1` indirilen tüm Stockfish dosyalarında bayt boyutu ve SHA-256 bütünlüğünü zorunlu tutar.
- **Ağ Erişimi Şeffaflığı:** Satranç analizi yerel çalışır; ancak uygulama şu üç durumda internete bağlanır: (1) `install-engines.ps1` ile tek seferlik motor indirme (`github.com` / `raw.githubusercontent.com`), (2) Chess.com PGN'leri yüklendiğinde isteğe bağlı oyuncu avatarı sorgusu (`api.chess.com` / `www.chess.com`) ve (3) doğrulanmış `images.chesscomfiles.com` avatar görsellerinin tarayıcıda yüklenmesi.

Ayrıntılar için bkz. [docs/security.md](docs/security.md) ve [SECURITY.md](SECURITY.md).

---

## Bilinen Sınırlamalar

- Çok iş parçacıklı Stockfish (`Threads=2`, 3 paralel işçi) sınır pozisyonlarında düğüm tabanlı doğal arama değişkenliği gösterebilir.
- Soğuk oyun analiz süresi CPU hızına ve termal koşullara bağlıdır.
- 60 saniyelik boşta kapatma sonrasında başlayan ilk tam oyun analizinde 3 analiz işçisinin yeniden açılması ~1,1–1,8 sn ek gecikme oluşturur.
- Aktif 80-ply Stockfish 19 tam oyun analizi 4 süreçte ~1,4 GB Working Set (~850 MB Private Bytes) kullanır; boşta tekrar ~426 MB WS / ~230 MB Private seviyesine iner.
- Şu an yalnızca Windows 10/11 doğrulanmıştır.

Ayrıntılar için bkz. [docs/known-limitations.md](docs/known-limitations.md).

---

## Dokümantasyon Dizini

- [Mimari](docs/architecture.md) · [Hamle Sınıflandırma](docs/classification.md) · [Performans](docs/performance.md) · [Testler](docs/testing.md) · [Güvenlik](docs/security.md) · [Varlık Üretimi](docs/asset-generation.md) · [Bilinen Sınırlamalar](docs/known-limitations.md)
- [CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)

---

## Lisans ve Katkıda Bulunanlar

- **Uygulama Kaynak Kodu:** **GNU General Public License v3.0 veya sonrası (`GPL-3.0-or-later`)** — Copyright (c) 2026 **Ahmet Çolak**. Bkz. [LICENSE](LICENSE) ve [LICENSE_SCOPE.md](LICENSE_SCOPE.md).
- **Özgün Varlıklar ve Üretim Scriptleri** (Premium SVG hamle rozetleri, panel simgeleri, sentez sesler, `grain.png` ve üretim scriptleri): **MIT** — bkz. [LICENSES/MIT.txt](LICENSES/MIT.txt).
- **Üçüncü Taraf Varlıklar ve Motorlar:**
  - **Cburnett Satranç Taşları** (Colin M.L. Burnett / Lichess `lila`): `GPL-2.0-or-later`
  - **Ahşap Tahta Dokuları** (Poly Haven): `CC0-1.0`
  - **ECO Açılış Verileri** (Lichess `chess-openings` + türetilmiş indeks): `CC0-1.0`
  - **Stockfish 19 ve Stockfish.js v19.0.0** (`install-engines.ps1` ile ayrıca indirilir): `GPL-3.0`
  - **python-chess** (`GPL-3.0-or-later`) ve geliştirme araçları (`pytest`, `Pillow`, `numpy`): bkz. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) ve [ASSET_PROVENANCE.md](ASSET_PROVENANCE.md).
