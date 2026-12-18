# Satranç rozetleri: kurallar ve kontrol sırası

Bu belge uygulamanın mevcut sınıflandırma kodunu açıklar. **Great**, kullanıcının örneklerinden tanımladığı özel kuraldır; Chess.com'un kesin algoritması olduğu iddia edilmez.

## Kısa karar sırası

Bir hamle için uygun rozet koşulları hesaplandıktan sonra seçim şu öncelikle yapılır:

1. **Book**
2. **Miss**
3. **Doğrulanmış yeni mat kaybı**: Blunder / Mistake / Inaccuracy
4. **Brilliant**
5. **Great**
6. Normal hamle kalitesi rozeti: **Best**, **Excellent**, **Good**, **Inaccuracy**, **Mistake** veya **Blunder**

Önceliği yüksek bir rozet sağlanıyorsa düşük öncelikli rozet görünmez. Örneğin Brilliant koşullarını da sağlayan bir hamle Miss ise sonuç Miss olur. Great’in sıradan geri alış filtresi Great’i iptal ederse uygulama normal rozet sonucuna geri döner; Good veya Excellent'ı kendiliğinden atamaz.

### Rozet Karar Akış Şeması (Flowchart)

```mermaid
flowchart TD
    Start(["Hamle Yapıldı (classify)"]) --> ChkBook{"Açılış kitabında var mı? (Book)"}

    ChkBook -- "Evet" --> BadgeBook["📖 Book (Kitap Hamlesi)<br/>(Kayıp: 0, Motor çağrılmaz)"]
    ChkBook -- "Hayır" --> EngineEval["Motor Analizi (before_ep, after_ep, ep_loss)"]
    
    EngineEval --> ChkMiss{"Mat veya Fırsat Kaçtı mı? (Miss)"}
    ChkMiss -- "Evet" --> BadgeMiss["❌ Miss (Kaçırılan Fırsat)"]
    
    ChkMiss -- "Hayır" --> MateGate{"Zorunlu/bitmiş konum değil ve<br/>yeni rakip matı iki karşılaştırmada doğrulandı mı?"}
    MateGate -- "Evet" --> MatePenalty["Konuma bağlı ceza:<br/>Blunder / Mistake / Inaccuracy"]
    MateGate -- "Hayır / belirsiz" --> ChkBrilliant{"Brilliant Şartları Sağlandı mı?<br/>Net feda >= 100, kayıp <= 0.01 EP,<br/>oynanan aday EP >= 0.42"}
    ChkBrilliant -- "Evet" --> BadgeBrilliant["💎 Brilliant (Harika Hamle)"]
    
    ChkBrilliant -- "Hayır" --> ChkGreat{"Fırsat veya kritik hamle yolu geçti mi?<br/>(Aynı aday grubu iki bütçede doğrulandı,<br/>zorunlu hamle ve geri alış vetosu yok)"}
    ChkGreat -- "Evet" --> BadgeGreat["🔷 Great (Kritik / Çok İyi Hamle)"]
    
    ChkGreat -- "Hayır" --> NormalEval["Standart EP Kayıp Derecelendirmesi"]
    
    NormalEval --> ChkBest{"En İyi Hamle mi veya ep_loss <= 0.005?"}
    ChkBest -- "Evet" --> BadgeBest["⭐ Best"]
    ChkBest -- "Hayır" --> ChkExc{"ep_loss <= 0.02?"}
    ChkExc -- "Evet" --> BadgeExc["🟢 Excellent"]
    ChkExc -- "Hayır" --> ChkGood{"ep_loss <= 0.05?"}
    ChkGood -- "Evet" --> BadgeGood["🟩 Good"]
    ChkGood -- "Hayır" --> ChkInac{"ep_loss <= 0.10?"}
    ChkInac -- "Evet" --> BadgeInac["🟡 Inaccuracy"]
    ChkInac -- "Hayır" --> ChkMistake{"ep_loss <= 0.20?"}
    ChkMistake -- "Evet" --> BadgeMistake["🟠 Mistake"]
    ChkMistake -- "Hayır" --> BadgeBlunder["🔴 Blunder"]
```

> Ayrıntılı alt adımlar ve kural şemaları için: [ROZET_FLOWCHART.md](ROZET_FLOWCHART.md)

## Motor puanı ve EP

Stockfish normal konumları centipawn (`cp`) olarak puanlar. Arayüzde `+100 cp`, yaklaşık `+1.00` piyon değerlendirmesi olarak gösterilir. Bu, motorun konum değerlendirmesidir; tahtada mutlaka tam bir piyon fazla olduğu anlamına gelmez.

Sınıflandırma cp farklarını doğrudan eşiklerle karşılaştırmaz. Önce puanı hamleyi yapan oyuncunun bakış açısına çevirir:

```text
mover_cp = cp                 (hamleyi Beyaz yapıyorsa)
mover_cp = -cp                (hamleyi Siyah yapıyorsa)
```

Ardından mevcut `expected_points()` dönüşümü uygulanır:

```text
EP = 1 / (1 + exp(-mover_cp / 160))
```

Girdi, uygulamada `mover_cp / 160` için `-60..+60` aralığında sınırlandırılır. EP `0..1` aralığındadır. EP `0.5` dengeli değerlendirmeyi, daha yüksek değer hamleyi yapan tarafın daha iyi durumunu, daha düşük değer daha kötü durumunu gösterir. Bu motor değerlendirmesinden üretilen bir puan beklentisidir; doğrudan kazanma olasılığı diye yorumlanmamalıdır.

Örneğin yaklaşık:

| Hamleyi yapan tarafın motor puanı | EP |
|---:|---:|
| `-100 cp` (`-1.00`) | `0.349` |
| `0 cp` | `0.500` |
| `+100 cp` (`+1.00`) | `0.651` |
| `+200 cp` (`+2.00`) | `0.777` |

Bu dönüşüm doğrusal değildir. Bu nedenle `0.05 EP` fark her konumda aynı cp farkına karşılık gelmez. Mat puanı varsa cp uydurulmaz: motorun bildirdiği kazanan tarafa EP `1`, kaybeden tarafa `0` verilir. Beraberlik veya cp bilgisi olmayan olağan puanda `expected_points()` `0.5` döndürür.

## Hamle kaybı ve normal rozetler

Hamle öncesi en iyi konum puanının EP'si `before_ep`, gerçekten oynanan hamleden sonra motorun verdiği EP `after_ep` olarak hesaplanır:

```text
signed_ep_loss = before_ep - after_ep
raw_ep_loss = max(0, signed_ep_loss)
```

`raw_ep_loss`, ayrı hamle öncesi ve hamle sonrası aramalarına dayanır. Great grubundaki aday farkı değildir.

Normal rozet şu sırayla belirlenir:

| Rozet | Kural |
|---|---|
| **Best** | Oynanan hamle hamle öncesi motorun en iyi hamlesiyse **veya** EP kaybı `≤ 0.005` ise |
| **Excellent** | Best değil ve EP kaybı `≤ 0.02` ise |
| **Good** | Öncekiler değil ve EP kaybı `≤ 0.05` ise |
| **Inaccuracy** | Öncekiler değil ve EP kaybı `≤ 0.10` ise |
| **Mistake** | Öncekiler değil ve EP kaybı `≤ 0.20` ise |
| **Blunder** | EP kaybı `> 0.20` ise |

Sınırlar dahilidir: örneğin tam `0.05` EP kaybı Good, `0.050001` ise Inaccuracy aralığındadır.

Motorun hamle öncesi en iyi hamlesi oynanmış, ancak ayrı hamle sonrası arama nedeniyle görünür bir kayıp oluşmuşsa `consistencyWarning` uygulanabilir. En iyi hamle için `raw_ep_loss > 0.02` olduğunda normal sınıflandırmada kullanılan `effective_ep_loss` sıfırlanır. Bu koruma normal değerlendirmede Best sağlar; doğrulanmış yeni mat kaybının rozetini iyileştiremez. `epLoss` dahil eski puan alanlarının anlamı korunur.

## Book

Hamle öncesi konum ve oynanan hamle açılış kitabındaki ECO hamleleriyle eşleşirse hamle doğrudan **Book** olur. Book en yüksek önceliktedir ve diğer rozet koşulları seçimi değiştirmez.

## Miss

Miss iki ayrı yoldan hesaplanır: kaçırılan mat ve kaçırılan büyük fırsat. Bu yollardan biri sağlanırsa **Miss**, Brilliant ve Great'ten önce seçilir.

### Kaçırılan mat ve mat konumlarında rozet kuralları

Bu bölümdeki mat mesafesi yalnızca hamleyi yapan tarafın kazandığı bir motor matıysa dikkate alınır (`winner == color`). Savunma hamlelerinde aşağıdaki yeni mat kaybı kontrolü, uygulanmazsa normal puan kaybı kullanılır. Oynanan hamle doğrudan mat ediyorsa hamle **Best** olur.

1. **Mat 1 (M1):** Oynanan hamle tahtada doğrudan mat etmediyse hamle **Miss** olur.
2. **Kısa Taktik Matlar (M2 ve M3):**
   - Hamleden sonra mat tamamen kaybolduysa hamle **Miss** olur.
   - Hamleden sonra mat devam ediyorsa, en hızlı devam yolunda mat mesafesinin 1 azalması beklenir (`hedef = before - 1`). Gecikme hesabı: `gecikme = after - (before - 1)`:
     - Gecikme $\le 0$ (örn. M3'ten M2'ye düşen veya M1'e indiren en hızlı hamle): **Best**
     - Gecikme 1 veya 2 (örn. tahtada hâlâ M3 kalan `h4` gibi hamleler 1 hamle uzatmış sayılır, veya M4 olanlar): **Excellent**
     - Gecikme $\ge 3$ (örn. M5 olanlar): **Good**
3. **Uzun Matlar (M4+):**
   - Motorun kök en iyi hamlesi oynandıysa (`is_best`), derinlik farkından dolayı ceza verilmez: **Best**.
   - Mat devam ediyorsa:
     - Gecikme $\le 0$ (planlanan hız): **Best**
     - Gecikme 1 veya 2 (1-2 hamle uzatanlar): **Excellent**
     - Gecikme $\ge 3$ (3+ hamle uzatanlar): **Good**
   - Mat kaybolduysa (Ezici kazanç güvenlik kontrolü):
     - Hamle sonrası konum hâlâ ezici kazançsa (`after_ep ≥ 0.85`, örn. vezir alma devamı): **Miss verilmez**, normal EP kaybına bırakılır (`Good`, `Inaccuracy` vb.).
     - Avantaj çöktüyse (`after_ep < 0.85`): **Miss** verilir.

### Kaçırılan fırsat

Bu yol mat Miss'i değilse ve aşağıdakilerin tümü sağlanıyorsa araştırılır:

- Oynanan hamle motorun en iyi hamlesi değil.
- Hamle geçmişi var; önceki konuma dönülebiliyor.
- Hamle öncesi `before_ep ≥ 0.70`.
- Hamlenin EP kaybı `≥ 0.10`.
- Hamle sonrası `after_ep ≤ 0.65`.

Uygulama bir önceki oyuncu hamlesinden hemen önceki konumun EP'sini de bulur. Büyük fırsat kazancı:

```text
opportunity_gain = before_ep - prior_position_ep
```

`opportunity_gain ≥ 0.15` ise hamle Miss olur. En iyi hamle ve gerekli koşulları sağlamayan hamleler bu aramadan geçmez.

## Konuma bağlı yeni mat kaybı

Kural sürümü: `custom-position-mate-loss-v1`. Bu bir proje sınıflandırma cezasıdır; gerçek kazanma olasılığı değildir.

Book ve mevcut Miss kararı önceliklidir. Zorunlu tek hamle, hamle öncesinde zaten rakibin zorunlu matı bulunan konumlar ve hamle öncesinde/sonrasında bitmiş veya beraberlik talep edilebilen oyunlar bu kurala girmez. Kontrol yalnızca hamle sonrası puan rakibin zorunlu matını gösterirse başlar; mat uzunluğu sınırı yoktur.

1. Geçmiş korunarak hamle öncesi aynı konumda **500.000 düğümlü serbest MultiPV**, en iyi üç yasal adayı bulur (daha az yasal hamle varsa hepsi).
2. Oynanan hamle dışındaki en iyi aday sabit alternatif seçilir. Bu alternatif ile oynanan hamle **500.000 düğümle** karşılaştırılır.
3. Aynı iki hamle **1.000.000 düğümle** tekrar karşılaştırılır.

Her karşılaştırma kendi tamamlanmış ortak derinliğindeki kesin, eksiksiz aday puanlarını kullanır. İkisinde de oynanan hamle rakibin matına girmeli, alternatifte rakibin matı görünmemelidir. Mat mesafesi değişebilir; kazanan taraf değişemez. Alternatif değiştirilmez. Eksik/bound puan, motor hatası, çelişki veya bütçe yetersizliğinde mevcut sınıflandırma korunur ve belirsizlik kaydedilir. İptalde analiz durur.

`x`, yalnızca o karşılaştırmadaki alternatifin hamleyi yapan taraf açısından piyon puanıdır. Siyah için beyaz lehine `+278 cp`, `x = −2.78` olur. Ceza tabanı bağlantıları:

| x | F(x) |
|---:|---:|
| −10 ve altı | 0.075 |
| −5 | 0.150 |
| −2 | 0.250 |
| 0 ve üstü | 0.500 |

Aralarda doğrusal interpolasyon uygulanır. Her karşılaştırmanın cezası `L = max(alternatif EP, F(x))`; alternatif oyuncunun kendi zorunlu matını gösteriyorsa `L = 1`. Nihai ceza iki karşılaştırmanın **küçük** değeridir. Serbest keşif veya ayrı hamle sonrası aramaların puanları bu hesaba karıştırılmaz.

`L > 0.20` Blunder, `0.10 < L ≤ 0.20` Mistake, `0.05 < L ≤ 0.10` Inaccuracy verir. Taban en az 0.075 olduğundan Good/Best çıkmaz. WDL ortalaması ve eski kök en iyi hamle koruması bu özel kararı hafifletemez; Brilliant/Great değerlendirmesi atlanır. İki karşılaştırmada da x = −1, −2.78 veya −3 ise Blunder; −5 ise Mistake; −10 veya daha kötü ise Inaccuracy çıkar.

`mateLossDecision`, sürüm, `applied`, `uncertain`, gerekçe, sabit alternatif, keşif sonucu, iki karşılaştırmanın puan/mat/derinlik bilgileri, ceza tabanları, cezaları ve nihai rozeti taşır. `epLoss` eski anlamıyla kalır; bu alanla yeni ceza eşit olmak zorunda değildir. Güvenilirlik tanısındaki `thresholdDistances.mateLoss`, yeni cezanın 0.10 ve 0.20 sınırlarına uzaklığıdır.

Ek istenen düğüm bütçesi hamle başına en fazla **2.000.000**; Brilliant geri kazanım bütçesinden ayrıdır. Motor, geçmiş, düğüm bütçesi, MultiPV sayısı ve kök hamle kümesi ayrımlı mevcut aday önbelleği kullanılır; isabetler bütçe tüketmez. Profilde `mateLossCalls`, `mateLossRequestedNodes`, `mateLossReportedNodes`, `mateLossMs` gerçek çağrıları (hata/iptal dahil) kaydeder. Motorun bildirmediği düğümler tahmin edilmez. Ham özellik önbelleğine karar yazılmaz; tekil ve tam oyun yolu aynı `classify()` fonksiyonunu kullanır.

Alternatifte motorun mat bulamaması teorik olarak mat bulunmadığını kanıtlamaz. Serbest aramanın seçtiği alternatif ve puanı da arama koşullarına bağlıdır; Nd5 için −2.78 sabit kabul edilmez. Gerçek motor sonuçları ve bu sınırlamanın örneği [doğrulama raporunda](output/MAT_KAYBI_DOGRULAMA.md) yer alır.

## Brilliant

Kural sürümü: `custom-quality-aware-sacrifice-v4`. Öncelik Book → Miss → doğrulanmış yeni mat kaybı → Brilliant → Great → normal rozettir.

- Hamle zorunlu olmamalıdır. Hamleden sonra rakibin alabileceği bütün at, fil, kale ve vezirler incelenir; feda edilen taşın oynanan taş olması gerekmez.
- Yasal alış zinciri hesabı (SEE) güvenilir ve rakip için pozitif olmalıdır. `Net feda = rakibin SEE kazancı − oynanan hamlenin materyal kazancı`; en az `100` materyal puanı gerekir. Rakibin oyunda fedayı kabul etmesi gerekmez.
- Hamle öncesi konum 500.000 düğümlü MultiPV ile değerlendirilir. Aynı tamamlanmış derinlikteki kesin aday puanları kullanılır.
- Hamleyi yapan oyuncu açısından `en iyi aday EP − oynanan hamle EP ≤ 0.01` ve **`oynanan hamle EP ≥ 0.42`** gerekir. Sınırlar dahildir; `1e-12` kayan nokta toleransı korunur. Zorunlu mat varsa korunmalıdır; daha uzun mat kabul edilir.
- İlk aday sayısı `min(3, yasal hamle sayısı)` olur. Oynanan hamle yoksa ve son aday hâlâ kalite bandındaysa sayı ikiye katlanır; üst sınır yasal hamle sayısıdır. Son aday bant dışındaysa görünmeyen hamle elenir.
- Ayrı hamle sonrası EP, başlangıç EP üst sınırı ve ikinci adaya fark Brilliant kapısı değildir. `secondGapEp` uyumluluk alanı korunur, bunun için ek arama yapılmaz.
- Motor hatası veya eksik sonuç yeni Brilliant kanıtı oluşturmaz; Great/normal değerlendirme devam eder. İptal edilen analiz durur.

### Kaliteyi koruyan materyal geri kazanımı

Ham SEE zaten en az 100 puan feda buluyorsa hızlı yol korunur. Ham SEE'nin reddettiği, ancak ilk alışın materyal değeri yeterli olan kabul varyantları, asıl hamle kalite kontrolünü geçtikten sonra Brilliant'a özel olarak yeniden hesaplanır. Great'in SEE hesabı değişmez.

Alış zincirinde fedayı yapan oyuncunun **her sırasında**, aynı karedeki geri alışlar ve başka karede hemen yapılabilen bütün yasal alışlar sabit UCI sırasıyla incelenir. Piyon, terfili alış ve geçerken alma dahildir; açmazdaki yasadışı hamleler dahil değildir. Sessiz hamle sonrası uzun taktik kazançlar aranmaz. Rakibin tercihleri için kalite şartı aranmaz.

1. Başka karedeki her alış için güvenilir SEE hesaplanır. Görünen taş değeri yerine, o alışla başlayan zincirin net kazancı kullanılır. Sıfır/negatif SEE kazanç sayılmaz.
2. 500.000 düğümlü serbest MultiPV en iyi üç adayı bulur (yasal hamle sayısı daha azsa hepsini).
3. İkinci 500.000 düğümlü karşılaştırma araması, serbest aramanın en iyi hamlesini, aynı karedeki bütün geri alışları ve başka karedeki pozitif SEE alışlarını birlikte içerir. Ayrı motor bütçesi açılmaz.
4. Aynı karedeki geri alış ancak **iki arama da** `EP kaybı > 0.01` veya zorunlu mat kaybını gösteriyorsa çıkarılır. İyi ve belirsiz geri alışlar korunur.
5. Başka karedeki alışın kazancı ise ancak **iki aramada da** en iyiden en fazla `0.01 EP` geride olduğu ve varsa matı koruduğu doğrulanırsa kullanılır. Daha uzun ama korunan mat geçerlidir.
6. Serbest aramada görünmeyen hamle, karşılaştırmada iyi olsa bile doğrulanmış sayılmaz. Serbest aramanın son adayı bant dışındaysa veya en iyi adayın matını korumuyorsa görünmeyen hamle kötü kabul edilebilir; son aday hâlâ bant içindeyse kalite belirsizdir.

Her aramanın adayları kendi en iyi devamıyla karşılaştırılır; iki aramanın puanları birbirinden çıkarılmaz. Aynı karedeki geri alış ve başka karedeki alış **alternatif minimax dallarıdır**. Başka karedeki alışın net SEE kazancı, zincirden sıfır kazançla çıkmanın yerine bir seçenek olur; ardından eski karedeki zincir eklenmez. Kazançlar iki kez sayılmaz.

Pozitif kazanç sağlayabilecek başka-kare alışının kalitesi veya SEE'si belirsizse ilgili kabul varyantı yeni feda kanıtı olamaz. Başka bağımsız, güvenilir bir kabul varyantı değerlendirmeye devam edebilir. Hamle başına en fazla **2.000.000 ek istenen motor düğümü** kullanılır; önbellek isabetleri bütçe tüketmez. SEE'nin kabul varyantı başına 10.000 ve hamle başına **toplam 50.000 düğüm** sınırına ham SEE, düzeltilmiş zincir ve başka karelerin SEE incelemeleri birlikte dahildir.

Önbellek ve yerel arama anahtarları motoru, kök konumu/geçmişi, bütçeyi, aday sayısını ve genişletilmiş kök hamle kümesini ayırır. Tekil ve tam oyun aynı hesabı kullanır; motor kararları ham `moveFeatures` önbelleğine yazılmaz. Güvenilirlik tanısındaki EP sınır uzaklığı merkezi `0.42` ayarından hesaplanır.

`brilliantDecision.sacrifice` içindeki mevcut alanlar korunur. `captures[].adjustedSee.alternativeCaptures[]`, konumu, `move`, `targetSquare`, `captureSquare`, `seeGain`, `reliable`, `seeReason`, iki aramanın `unrestricted`/`comparison` kalite ve `mateLost` gözlemlerini, `status`, `reason`, `usedInMaterial` ve `selectedAtNode` alanlarını içerir. `usedInMaterial` alternatifin minimax hesabına girdiğini; `selectedAtNode` o düğümde en iyi materyal sonucunu verdiğini belirtir. `adjustedNetSacrifice` nihai fedayı, `adjustedMaterialChange` oyuncunun materyal değişimini, `adjustedReason` ret/belirsizlik gerekçesini gösterir. Belirsiz sonuçta net feda `null` olur.

Maliyet profilde `brilliantRecoveryCalls`, `brilliantRecoveryRequestedNodes`, `brilliantRecoveryNodes` ve `brilliant-recovery` çağrılarında gösterilir. Bildirilen motor düğümleri kontrol aralığı nedeniyle istenen bütçeden biraz farklı olabilir.

- **8.Nxd4:** `+100 − 320 + 330 = +110`. Kaliteli Bxb7'nin SEE kazancı 330'dur; düzeltilmiş net feda −110 olur. Bu varyant Brilliant kanıtı değildir; Great/normal sınıflandırma devam eder.
- **Rxa6+:** ham net feda `500 − 320 − 100 = 80`. Bxa6 iki aramada da kötüyse ve kaliteli başka-kare kazancı yoksa düzeltilmiş feda `500 − 320 = 180` olur; Brilliant korunur.

Bu proje kuralı Chess.com'un özel algoritması değildir. Küçük seçilmiş örnek kümesi genel yanlış pozitif oranını ölçemez. Testler: `python -m unittest discover -s tests`. İki motor doğrulaması: `python output/verify_brilliant_rule.py`; rapor: `output/BRILLIANT_ALTERNATIF_DOGRULAMA.md`.

## Great

Great iki bağımsız yoldan verilebilir. İki yol aynı aday grubunu ve motor
aramalarını kullanır:

| Yol | Gerekli kanıt |
|---|---|
| Fırsatı değerlendirme | Rakibin son hamlesi en az `0.10 EP` kazandırmış; grup farkı iki aramada da en az `0.05 EP` |
| Kritik hamleyi bulma | Grup farkı iki aramada da en az `0.10 EP`; fırsat artışı gerekmiyor |

Fırsat yolu için son hamleden önceki konum `board.move_stack` geçmişinden geri
alınır ve doğrulanır. Fark iki konumda da cevap verecek oyuncunun bakış açısından hesaplanır:

```text
opportunity_ep_gain = current_before_ep - prior_position_ep
opportunity_ep_gain >= 0.10
```

Fark işaretlidir; cevap verecek oyuncunun EP'si düşmüşse mutlak fark büyük olsa
bile kapı açılmaz. Geçmiş yoksa, geçmiş güvenilir değilse veya iki konumdan
birinin analizi alınamıyorsa yalnızca fırsat yolu kapanır. Kritik hamle yolu
geçerli, geçmişsiz FEN'de de çalışır. Miss ve Great kontrolleri aynı
önceki konum analizini paylaşır. Tam oyun analizinde bu, önceki yarım hamlenin
zaten hesaplanmış analizidir.

Great eşikleri uygulamada ayrı sabitlerdir:

```text
GREAT_GROUP_TOLERANCE_EP = 0.05
GREAT_GROUP_MIN_GAP_EP   = 0.05
GREAT_GROUP_MAX_SIZE     = 2
GREAT_CRITICAL_MIN_GAP_EP = 0.10
```

Book, Miss ve Brilliant seçilmiyorsa ve hamle zorunlu değilse Great değerlendirilir. Hamle öncesi konumda gerçek bir MultiPV araması yapılır. Aday sayısı `min(3, yasal hamle sayısı)` olur. Bir veya sıfır yasal hamle varsa Great verilmez.

Motorun aday puanları hamleyi yapan tarafın bakış açısına çevrilip **aynı `expected_points()` fonksiyonuyla** EP'ye dönüştürülür. Adaylar büyükten küçüğe sıralanır:

```text
E1 ≥ E2 ≥ E3
G = {hamle | E1 - EP(hamle) ≤ 0.05}
```

İki yolun ortak aday koşulları şunlardır:

1. Birden fazla yasal hamle bulunmalı.
2. G yalnızca bir veya iki hamle içermeli. İlk üç adayın hepsi G içindeyse Great verilmez.
3. Gerçekte oynanan hamle G içinde olmalı. En iyi aday olması gerekmez; ikinci aday da gruptaysa Great alabilir.
4. G dışında bir aday bulunmalı. Örneğin yalnızca iki yasal hamle varsa ve ikisi de G içindeyse dışarıda alternatif olmadığından Great verilmez.
5. En düşük grup EP'siyle grup dışındaki en iyi alternatifin EP farkı en az `0.05` olmalı:

   ```text
   group_gap_ep = min(EP, G) - EP(en iyi grup dışı aday)
   group_gap_ep ≥ 0.05
   ```

6. Koşullar artan analiz bütçesinde de korunmalı.

İlk arama `50.000` düğümle yapılır. Grup koşulları ve iki yoldan en az birinin başlangıç şartları sağlanırsa `100.000` düğümle doğrulanır. Her aramada tamamlanmış, sınırlandırılmamış aday puanları tek bir ortak derinlikten gelmelidir. Grup üyeleri aynı kalmalıdır; sıraları veya dış alternatif değişebilir. Eksik, hatalı veya iptal edilmiş doğrulama Great veremez.

Kritik yol için grup farkı **iki aramada da** en az `0.10 EP` olmalıdır. Doğrulamada fark `0.10` altına düşerse kritik yol kapanır; fırsat yolu ayrıca sağlanıyorsa `0.05 EP` farkla Great hâlâ verilebilir. Sınırlar yuvarlanmamış EP değerlerinde `1e-12` aritmetik toleransla karşılaştırılır.

Kritik yol savunmayı, eşitliği korumayı veya kazanılan konumu korumayı tanıyabilir. Fırsat artışı sıfır ya da negatif olabilir; şah altında olma şartı yoktur. İki yol da `raw_ep_loss`, `after_ep` veya normal Good/Best etiketiyle elenmez. Bütün hamlelerin EP'si aynıysa yalnızca matı geciktirmek Great gerekçesi değildir.

İki yol toplamda en fazla bir `50.000` ve bir `100.000` düğümlü arama paylaşır. Fırsat kapısında eskiden elenen konumlar da artık tarandığı için tam oyun analizi uzayabilir. Mevcut profil sayaçları arama çağrılarını, sürelerini ve düğümlerini kaydeder. Motor kanıtı önbellekten kullanılabilir; geçmişe bağlı karar ve geri alış filtresi her seferinde hesaplanır.

### Sıradan geri alış filtresi

Grup ve kararlılık koşulları sağlansa bile aşağıdaki sıradan geri alış Great'i engeller:

- Önceki hamle gerçekten bir taş almış olmalı. Kontrol, hamle geçmişini geri sarıp önceki hamlenin yasal olduğunu doğrular.
- Oynanan hamle, az önce taşı alan rakip taşı onun **hamlenin hedef karesinde** geri almalı.
- O hedef karede taş alabilen yasal hamlelerin toplam sayısı tam bir olmalı. Sayı ilk üç motor adayından değil, bütün yasal geri alışlardan bulunur. Açmazdaki yasadışı hamle sayılmaz.
- Geri alış terfi hamlesi olmamalı.
- Hamle öncesi konumdan hesaplanan SEE sıfır veya pozitif olmalı (`SEE ≥ 0 cp`).

SEE, alınan taşın değerini tek başına kullanmaz. Oynanan alıştan başlayarak aynı karedeki yasal alış devamlarını ve mevcut `PIECE_VALUE` taş değerlerini hesaplar. Tahta her alıştan sonra güncellendiği için açılan hatlar, açmazlar, şah güvenliği ve terfi materyal farkı hesaba katılır. Taraf yasal olarak başka bir hamle yapabiliyorsa alış dizisini durdurabilir. Bu, aynı karedeki materyal değişimine bakan statik bir hesaptır; diğer taktikleri aramaz. SEE en fazla `10.000` arama düğümü kullanır. Güvenilir SEE üretilemezse filtre Great'i engellemez.

Geçerken almada alınan piyonun karesi, hamlenin hedef karesinden farklıdır. Geri alışın doğrudanlığı, önceki taşı alan taşın bulunduğu hedef kare üzerinden kontrol edilir. Önceki hamle veya tahta geçmişi yoksa FEN'den geri alış varsayılmaz.

Bu filtre yalnızca Great uygunluğunu kaldırır. Hamle daha önce hesaplanan normal rozete döner. Multiple geri alış, negatif SEE, terfi veya eksik geçmiş Great için artı puan değildir; yalnızca bu filtreyi devre dışı bırakır.

## Sade örnek

Hamle öncesi aday EP'leri `A = 0.651`, `B = 0.622`, `C = 0.500` olsun. En iyi adaydan `0.05` içinde olanlar `G = {A, B}` olur. Grup dışındaki en iyi aday C olduğundan:

```text
group_gap_ep = 0.622 - 0.500 = 0.122
```

B oynanmış, iki bütçede aynı grup ve fark korunmuş, sıradan geri alış filtresi de engellememişse Great verilir. Ayrı hamle sonrası arama `after_ep = 0.622` buldu varsayılırsa normal EP kaybı `0.651 - 0.622 = 0.029` ve normal rozeti Good olurdu. Seçim önceliğinde Great, Good'un önüne geçer. Gerçek oyunda hamle sonrası puan ayrıca analiz edilir; bu basitleştirilmiş örnekte aday puanıyla aynı alındı.

## `greatDecision` inceleme alanları

Book olmayan hamlelerin sınıflandırma çıktısındaki `greatDecision` nesnesi Great incelemesini açıklar. İçerik, öncelikli bir rozet veya zorunlu hamle nedeniyle inceleme atlandıysa bunu da belirtir. Great adaylarında `analyses` her bütçenin sıralı adaylarını, EP'lerini, grup üyelerini ve grup farkını saklar. Ayrıca kural kimliği, `awarded`, karar/kararlılık gerekçesi ve sıradan geri alış filtresi alanları bulunur:

| Alan | Anlamı |
|---|---|
| `rule` | Great kural sürümü (`custom-ep-dual-gate-group-v3`) |
| `awarded` | Great koşulları ve varsa geri alış filtresi sonucunda rozet verilip verilmediği |
| `reason` | Great kararının kısa gerekçesi |
| `opportunityEpGain` | Rakibin son hamlesinin cevap verecek oyuncuya kazandırdığı işaretli EP farkı |
| `opportunityGatePassed` | Farkın en az `0.10 EP` olup olmadığı; Great kontrolü atlandıysa `null` olabilir |
| `opportunityGateReason` | Fırsat kapısının geçilme veya kapanma nedeni |
| `criticalMoveGatePassed` | İki aramada doğrulanmış kritik yol sonucu; kontrol atlandıysa `null` |
| `criticalMoveGateReason` | Kritik yolun doğrulama, başarısızlık veya atlanma nedeni |
| `qualifiedPaths` | Geri alış vetosundan önce yeterli bulunan yollar: `opportunity`, `criticalMove`, ikisi veya boş liste |
| `analyses[].criticalMoveGapPassed` | O bütçenin grup farkının `0.10 EP` eşiğini geçmesi; fark hesaplanamadıysa `null` |
| `candidates` | İlk analizdeki en iyi adaylar, EP puanları ve hamleleri |
| `group` | İlk analizde iyi hamle grubundaki hamleler |
| `groupGapEp` | Grubun alt sınırıyla dışarıdaki en iyi aday arasındaki EP farkı |
| `outsideMove` | İlk analizde gruptaki en iyi dış aday |
| `analyses` | Başlangıç ve doğrulama bütçelerindeki grup/aday kanıtı |
| `stability` | Grup üyeliği ile ortak `0.05 EP` farkın korunması; tek başına kritik yolun geçtiği anlamına gelmez |
| `directRecapture` | Önceki hamle geçmişine göre doğrudan geri alış; bilinmiyorsa `null` |
| `legalRecaptureCount` | Hedef karedeki tüm yasal geri alış hamlelerinin sayısı |
| `seeCp` | Geri alışın hesaplanan SEE değeri; hesaplanmadıysa `null` |
| `seeReason` | SEE hesabının tamamlanma veya kullanılamama nedeni |
| `recaptureFilterBlocked` | Sıradan geri alış filtresinin Great'i engelleyip engellemediği |
| `recaptureFilterReason` | Engelleme, muafiyet veya veri eksikliği gerekçesi |

## Uygulama kaynakları

- Eşikler ve rozet seçimi: `app.py` içindeki `CLASSIFICATION`, `normal_ep_label()` ve `select_classification_label()`.
- EP ve Great grup kontrolü: `expected_points()`, `great_group()` ve `great_decision()`.
- Miss / Brilliant / normal kontroller: `missed_mate_opportunity()`, `miss_opportunity()` ve `classify()`.
- Sıradan geri alış ve SEE: `ordinary_recapture_filter()` ve `static_exchange_evaluation()`.
