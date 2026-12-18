# Rozet (Badge) Sınıflandırma Akış Şeması (Flowchart)

Bu belge, satranç uygulamasındaki hamle rozeti belirleme mantığının görsel karar ağaçlarını, eşik değerlerini ve **yeni geliştirilmiş/güvenlik kontrollü mat değerlendirme modelini** içerir.

---

## 1. Ana Karar Ağacı (Öncelik Sırası)

```mermaid
flowchart TD
    Start(["Hamle Yapıldı (classify)"]) --> ChkBook{"Açılış kitabında var mı? (Book)"}

    ChkBook -- "Evet" --> BadgeBook["📖 Book (Kitap Hamlesi)<br/>(Kayıp: 0, Motor çağrılmaz)"]
    
    ChkBook -- "Hayır" --> EngineEval["Motor Analizi (before_ep, after_ep, ep_loss)"]
    
    EngineEval --> ChkMiss{"Mat veya Büyük Fırsat Kaçtı mı? (Miss)"}
    ChkMiss -- "Evet" --> BadgeMiss["❌ Miss (Kaçırılan Fırsat)"]
    
    ChkMiss -- "Hayır" --> ChkNewMate{"Tek yasal hamle / bitmiş oyun değil;<br/>önceden rakip matı yok ve<br/>yeni rakip matı iki karşılaştırmada doğrulandı mı?"}
    ChkNewMate -- "Evet" --> MatePenalty["Konuma bağlı ceza:<br/>L > 0.20 Blunder; L > 0.10 Mistake;<br/>diğer durumda Inaccuracy"]
    ChkNewMate -- "Hayır / belirsiz" --> ChkBrilliant{"Brilliant şartları sağlandı mı?<br/>Net feda >= 100, kayıp <= 0.01 EP,<br/>oynanan aday EP >= 0.42, mat korunuyor"}
    ChkBrilliant -- "Evet" --> BadgeBrilliant["💎 Brilliant (Harika Hamle)"]
    
    ChkBrilliant -- "Hayır" --> ChkGreat{"Fırsat veya kritik hamle yolu geçti mi?<br/>(Aynı aday grubu iki bütçede doğrulandı,<br/>zorunlu hamle ve geri alış vetosu yok)"}
    ChkGreat -- "Evet" --> BadgeGreat["🔷 Great (Kritik / Çok İyi Hamle)"]
    
    ChkGreat -- "Hayır" --> NormalEval["Standart EP Kayıp Derecelendirmesi"]
    
    NormalEval --> ChkBest{"En İyi Hamle mi veya ep_loss <= 0.005?"}
    ChkBest -- "Evet" --> BadgeBest["⭐ Best (En İyi)"]
    
    ChkBest -- "Hayır" --> ChkExc{"ep_loss <= 0.02?"}
    ChkExc -- "Evet" --> BadgeExc["🟢 Excellent (Mükemmel)"]
    
    ChkExc -- "Hayır" --> ChkGood{"ep_loss <= 0.05?"}
    ChkGood -- "Evet" --> BadgeGood["🟩 Good (İyi)"]
    
    ChkGood -- "Hayır" --> ChkInac{"ep_loss <= 0.10?"}
    ChkInac -- "Evet" --> BadgeInac["🟡 Inaccuracy (Küçük Hata)"]
    
    ChkInac -- "Hayır" --> ChkMistake{"ep_loss <= 0.20?"}
    ChkMistake -- "Evet" --> BadgeMistake["🟠 Mistake (Hata)"]
    
    ChkMistake -- "Hayır" --> BadgeBlunder["🔴 Blunder (Büyük Hata)"]
```

---

## 2. Geliştirilmiş ve Güvenlik Kontrollü Mat Karar Şeması (Yeni Model)

Kullanıcının sadeleştirme fikrini temel alan; **derinlik dalgalanması**, **mat bozulsa da ezici üstünlük sürdürme** ve **taraf kontrolü** güvenlik önlemleriyle güçlendirilmiş akış:

```mermaid
flowchart TD
    MStart(["Mat Konumu Değerlendirmesi"]) --> SafeColor{"Güvenlik Kontrolü 1:<br/>Biz mi mat ediyoruz?<br/>(winner == color)"}
    
    SafeColor -- "Hayır (Rakip mat ediyor)" --> DefEval["Savunma Konumu:<br/>Yeni mat kaybı kontrolü;<br/>uygulanmazsa mevcut sınıflandırma"]
    
    SafeColor -- "Evet" --> M1Check{"Hamle öncesi M1 mi?"}
    
    %% M1 Dalı
    M1Check -- "Evet" --> DidMate{"Oynanan hamle mat etti mi?"}
    DidMate -- "Evet" --> BadgeM1Best["⭐ Best (Oyun Bitti)"]
    DidMate -- "Hayır" --> BadgeM1Miss["❌ Miss (M1 Kaçırıldı)"]
    
    %% M2+ Dalı
    M1Check -- "Hayır (M2, M3 veya M4+)" --> SafeRoot{"Güvenlik Kontrolü 2:<br/>Motorun o anki en iyi hamlesi mi?<br/>(is_best == True)"}
    
    SafeRoot -- "Evet (Root Best)" --> BadgeBestMate["⭐ Best<br/>(Derinlik artışından ceza almaz)"]
    
    SafeRoot -- "Hayır" --> StillMate{"Hamleden sonra hâlâ zorunlu mat şansı var mı?"}
    
    %% Matın Bozulduğu Durum
    StillMate -- "Hayır (Mat Bozuldu)" --> SafeCrushing{"Güvenlik Kontrolü 3:<br/>Pozisyon hâlâ ezici kazanç mı?<br/>(after_ep >= 0.85 veya Eval >= +10.00)"}
    SafeCrushing -- "Evet (Örn: Bedava Vezir Alındı)" --> SafeNormal["Normal Kaliteye Bırak:<br/>Inaccuracy / Good<br/>(Haksız Miss verilmez)"]
    SafeCrushing -- "Hayır (Avantaj Çöktü/Kayboldu)" --> BadgeLostMiss["❌ Miss (Kazanç Kaçırıldı)"]
    
    %% Matın Devam Ettiği Durum (Mesafe Kontrolü)
    StillMate -- "Evet (Mat Devam Ediyor)" --> DistanceCalc{"Kaç hamle uzadı?<br/>Gecikme = after_dist - (before_dist - 1)"}
    DistanceCalc -- "<= 0 hamle (M3'ten M2'ye düştü, tam hız)" --> BadgeShortened["⭐ Best"]
    DistanceCalc -- "1 veya 2 hamle uzadı (Hâlâ M3 kaldı veya M4 oldu)" --> BadgeExcMate["🟢 Excellent<br/>(Mat hattı korundu, hafif uzadı)"]
    DistanceCalc -- "3 veya daha fazla hamle uzadı (Örn: M5 oldu)" --> BadgeGoodMate["🟩 Good<br/>(Mat hattı korundu, yavaşladı)"]
```

### Güvenlik Kontrollerinin Açıklaması ve Mantığı

| Güvenlik Kontrolü | Çözdüğü Risk / Problem | Nasıl Çalışır? |
| :--- | :--- | :--- |
| **1. Taraf Kontrolü (`winner == color`)** | Rakibin mat tehdidi altındayken oyuncunun savunma hamlelerine yanlışlıkla Miss verilmesini engeller. | Bu alt şema oyuncunun kazandığı matlar içindir; yeni rakip matı ayrı doğrulanır. |
| **2. Kök En İyi Hamle Koruması (`is_best`)** | Stockfish'in arama derinliği arttığında (horizon effect) hamle sayısını güncellemesi sonucu oluşan haksız cezaları engeller. | Hamle öncesinde motorun 1. sıradaki önerisi oynanmışsa, arama derinliği artsa dahi hamle doğrudan **Best** kabul edilir. |
| **3. Ezici Kazanç Koruması (`after_ep >= 0.85`)** | Mat serisi bozulsa dahi rakibin vezirini alıp `+15.00` öne geçen oyuncuya **Miss** damgası vurulmasını önler. | Mat serisinden çıkılsa bile konum tamamen kazanılmış kalıyorsa hamle `Miss` olmaz; normal EP kaybına göre derecelendirilir. |
| **4. Mat Uzama / Gecikme Hesabı** | Bir hamle oynandığında en hızlı devam yolunda mat mesafesi 1 azalmalıdır (`after = before - 1`). | `gecikme = after - (before - 1)` formülüyle; M3'ten M2'ye düşen hamleler **Best**; M3'te kalan hamleler matı 1 hamle uzattığı için **Excellent** alır. |

---

## Konuma bağlı yeni mat kaybı · v1

Book/Miss sonrasında; zorunlu tek hamle ve bitmiş/beraberlik talep edilebilir konumlar hariç:

```mermaid
flowchart TD
    Start["Hamle sonrası rakibin zorunlu matı"] --> Prior{"Önceden de rakibin matı var mı?"}
    Prior -- "Evet" --> Keep["Mevcut sınıflandırmayı koru"]
    Prior -- "Hayır" --> Free["Aynı kök ve geçmiş: 500.000 serbest MultiPV<br/>En iyi üç yasal aday veya hepsi"]
    Free --> Alt{"Oynanan dışındaki en iyi alternatifte<br/>rakibin matı görünmüyor mu?"}
    Alt -- "Hayır / eksik" --> Unknown["Belirsizliği kaydet; mevcut sınıflandırmayı koru"]
    Alt -- "Evet" --> Pair["Sabit alternatif + oynanan hamle<br/>500.000 ve 1.000.000 düğüm"]
    Pair --> Exact{"Her arama kendi ortak tamamlanmış derinliğinde<br/>kesin ve eksiksiz mi? İkisinde de yalnız<br/>oynanan hamle rakibin matına giriyor mu?"}
    Exact -- "Hayır / hata / bütçe yetmedi" --> Unknown
    Exact -- "Evet" --> Loss["Her aramada x = alternatifin oyuncu açısından piyon puanı<br/>L = max(alternatif EP, F(x)); kendi matıysa L = 1"]
    Loss --> Minimum["İki L değerinin küçüğü<br/>WDL ve eski kök en iyi koruması uygulanmaz"]
    Minimum --> Badge["L > 0.20: Blunder<br/>0.10 < L <= 0.20: Mistake<br/>0.05 < L <= 0.10: Inaccuracy"]
```

`F(x)` bağlantıları: `(-10, 0.075)`, `(-5, 0.150)`, `(-2, 0.250)`, `(0, 0.500)`; aralarda doğrusal, dışarıda sabit. Bu bir sınıflandırma cezasıdır, gerçek kazanma olasılığı değildir. Mat uzunluğu sınırı yoktur; mesafe değişebilir, kazanan taraf korunmalıdır. İptal analizi durdurur. Alternatifte mat bulunamaması teorik kanıt değildir.

Yeni ceza `mateLossDecision` içindedir; mevcut `epLoss` değişmez. En fazla 2 milyon ek istenen düğüm kullanılır; önbellek isabeti ücretsizdir. Ayrıntılar: [sınıflandırma belgesi](ROZET_SINIFLANDIRMA.md).

## 3. Genel Fırsat Kaçırma (Matsız Konumlar İçin Miss)

Tahtada herhangi bir zorunlu mat yokken standart kaçırılan fırsatlar bu şemaya tabidir:

```mermaid
flowchart TD
    GStart(["Genel Fırsat Kontrolü"]) --> G1{"is_best == False mu?"}
    G1 -- "Hayır" --> GNo["Miss Değil"]
    G1 -- "Evet" --> G2{"before_ep >= 0.70 mu?<br/>(Oyuncu net üstün müydü?)"}
    G2 -- "Hayır" --> GNo
    G2 -- "Evet" --> G3{"ep_loss >= 0.10 mu?<br/>(Ciddi kayıp yaşandı mı?)"}
    G3 -- "Hayır" --> GNo
    G3 -- "Evet" --> G4{"after_ep <= 0.65 mi?<br/>(Avantaj kaybedildi mi?)"}
    G4 -- "Hayır" --> GNo
    G4 -- "Evet" --> G5{"opportunity_gain >= 0.15 mi?<br/>(Rakibin az önceki hatası harcandı mı?)"}
    G5 -- "Evet" --> GMiss["❌ Miss (Genel Fırsat Kaçırma)"]
    G5 -- "Hayır" --> GNo
```

---

## 4. Brilliant (Harika Hamle) Detay Şeması

```mermaid
flowchart TD
    Start["Brilliant değerlendirmesi · v4"] --> Forced{"Zorunlu hamle mi?"}
    Forced -- "Evet" --> No["Brilliant verilmez"]
    Forced -- "Hayır" --> Raw{"Ham SEE: net feda en az 100 mü?"}
    Raw -- "Evet" --> Quality["500.000 düğüm: asıl hamlenin kalitesi"]
    Raw -- "Hayır" --> Potential{"İlk alışın değeri<br/>yeterli feda ihtimali veriyor mu?"}
    Potential -- "Hayır" --> No
    Potential -- "Evet" --> Quality
    Quality --> Good{"Kayıp en fazla 0.01 EP,<br/>oynanan aday EP en az 0.42<br/>ve varsa mat korunuyor mu?"}
    Good -- "Hayır" --> No
    Good -- "Evet" --> Proven{"Ham feda zaten kanıtlı mı?"}
    Proven -- "Evet" --> Yes["Brilliant"]
    Proven -- "Hayır" --> Captures["Feda yapanın zincirdeki her sırasında:<br/>aynı kare geri alışları + başka kare yasal alışları<br/>Başka karede net SEE hesapla"]
    Captures --> Recovery["500.000 serbest + 500.000 karşılaştırma<br/>En iyi hamle + geri alışlar + pozitif SEE alışları"]
    Recovery --> Direct["Aynı kare: yalnız iki aramada kötü dalı çıkar<br/>İyi veya belirsiz geri alışları koru"]
    Direct --> Unknown{"Potansiyel pozitif başka-kare alışının<br/>SEE veya kalitesi belirsiz mi?"}
    Unknown -- "Evet" --> Next["Bu kabul varyantı kanıt olamaz<br/>Varsa bağımsız kabul varyantına devam et"]
    Next --> Witness{"Başka güvenilir feda kanıtı var mı?"}
    Witness -- "Evet" --> Yes
    Witness -- "Hayır" --> No
    Unknown -- "Hayır" --> Exit["İki aramada iyi başka-kare alışının<br/>net SEE kazancını alternatif dal olarak kullan<br/>Aynı kare zinciriyle toplama"]
    Exit --> Adjusted{"Güvenilir düzeltilmiş net feda<br/>en az 100 mü?"}
    Adjusted -- "Evet" --> Yes
    Adjusted -- "Hayır" --> Witness
```

Ek motor bütçesi hamle başına 2 milyon istenen düğümdür. Ham, düzeltilmiş ve başka-kare SEE incelemeleri toplam 50.000 düğümü paylaşır. Zorunlu mat kaybı ayrıca kontrol edilir; daha uzun mat kabul edilir. Serbest aramada görünmeyen alış, son aday hâlâ kalite bandındaysa belirsizdir; yalnız karşılaştırma puanıyla iyi sayılamaz. Sessiz hamle sonrasındaki uzun taktik kazançlar kapsam dışıdır.

Nxd4: `+100 − 320 + 330 = +110` materyal değişimi; feda yok. Rxa6+: kötü Bxa6 çıkarılınca ve kaliteli başka-kare alış yoksa net feda `180` kalır.


---

## 5. Great (Kritik Hamle) ve Geri Alış Filtresi Detay Şeması

```mermaid
flowchart TD
    GStart(["Great Değerlendirmesi"]) --> GForced{"Hamle zorunlu mu?"}
    GForced -- "Evet" --> NotGreat["Great Değil"]
    
    GForced -- "Hayır" --> GOpponent["Fırsat artışını varsa geçmişten hesapla<br/>Geçmiş yoksa yalnızca fırsat yolu kapalı"]
    GOpponent --> GInit["İlk Analiz (50.000 düğüm) MultiPV"]
    GInit --> GGroup{"Grup Şartı:<br/>G = {h | E1 - EP(h) <= 0.05}<br/>- |G| = 1 veya 2<br/>- Oynanan hamle G içinde<br/>- Grup farkı >= 0.05"}
    
    GGroup -- "Hayır" --> NotGreat
    GGroup -- "Evet" --> GPath{"Fırsat artışı >= 0.10<br/>VEYA grup farkı >= 0.10?"}
    GPath -- "Hayır" --> NotGreat
    GPath -- "Evet" --> GVerif["Doğrulama Analizi (100.000 düğüm)"]
    
    GVerif --> GStable{"Grup her iki bütçede de<br/>birebir aynı ve kararlı mı?"}
    GStable -- "Hayır" --> NotGreat
    
    GStable -- "Evet" --> GQualified{"En az bir yol iki bütçede de yeterli mi?<br/>Fırsat: artış >= 0.10, iki fark >= 0.05<br/>Kritik: iki fark >= 0.10"}
    GQualified -- "Hayır" --> NotGreat
    GQualified -- "Evet" --> GRecap{"Sıradan Geri Alış Filtresi Engelliyor mu?<br/>- Önceki hamle taş aldı<br/>- Aynı karede tek yasal geri alış var<br/>- Terfi değil ve SEE >= 0 cp"}
    
    GRecap -- "Evet (Filtreye Takıldı)" --> NotGreat
    GRecap -- "Hayır (Muaf veya Sıradan Değil)" --> AwardGreat["🔷 Great Onaylandı!"]
```

---

## 6. Standart Hamle Kalitesi (Normal Labels)

```mermaid
flowchart LR
    subgraph EP_Loss ["Beklenen Puan Kaybı (ep_loss) Aralıkları"]
        direction TB
        L0["ep_loss <= 0.005 veya is_best"] --> B["⭐ Best"]
        L1["0.005 < ep_loss <= 0.02"] --> E["🟢 Excellent"]
        L2["0.02 < ep_loss <= 0.05"] --> G["🟩 Good"]
        L3["0.05 < ep_loss <= 0.10"] --> I["🟡 Inaccuracy"]
        L4["0.10 < ep_loss <= 0.20"] --> M["🟠 Mistake"]
        L5["ep_loss > 0.20"] --> BL["🔴 Blunder"]
    end
```
